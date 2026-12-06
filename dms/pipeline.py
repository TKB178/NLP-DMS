"""The DMS itself: ingest documents, then search them by entity.

Search falls back in three steps, stopping at the first that finds something:
  1. exact    - an entity equals or contains the query
  2. fuzzy    - an entity is spelt almost like the query (typos, OCR errors)
  3. similar  - an entity of the same type means something close
                (e.g. "Johor Bahru" not found -> documents with "Kuala Lumpur")
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from dms.extract import SUPPORTED_EXTS, extract
from dms.merchants import DEFAULT_LIST, MerchantList
from dms.ner import Entity, extract_entities, guess_label, normalise
from dms.similar import Embedder, fuzzy_matches, semantic_matches
from dms.store import Store

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "dms.sqlite3"

# Lowest cosine similarity for a "similar" match. When the query is recognised as a
# place, organisation, etc., any entity of that type is a fair stand-in, so the bar is
# low: real towns the embedding model barely knows still score 0.4-0.5 ("Klang" ->
# "Kuching" 0.43). An unrecognised query is compared with every entity, and there
# nonsense scores 0.3-0.45 ("qwxzv" -> an invoice number 0.32), so the bar is higher.
# Some real towns score under even the low bar ("Alor Setar" -> "Perak" 0.26), so a
# recognised query always keeps its single closest entity of that type.
SIMILAR_MIN_SCORE = 0.3
UNTYPED_MIN_SCORE = 0.5

# NER mode -> (use_rules, use_model). "model" is spaCy en_core_web_sm.
NER_MODES = {"hybrid": (True, True), "rules": (True, False), "model": (False, True)}


@dataclass
class Hit:
    doc_id: int
    filename: str
    path: str
    text: str
    matched: list[Entity]       # entities to highlight
    entities: list[Entity]      # every entity in the document
    score: float


@dataclass
class SearchResult:
    query: str
    match_type: str                                   # "exact", "fuzzy", "similar", "none"
    terms: list[tuple[str, str, float]] = field(default_factory=list)  # (entity, label, score)
    hits: list[Hit] = field(default_factory=list)

    @property
    def message(self) -> str:
        if self.match_type == "exact":
            return f"Found '{self.query}' in {len(self.hits)} document(s)."
        if self.match_type == "none":
            return f"'{self.query}' was not found, and no similar entity was found."
        shown = ", ".join(f"{t} ({s:.2f})" for t, _, s in self.terms)
        kind = "similar spelling" if self.match_type == "fuzzy" else "similar entities"
        return f"'{self.query}' was not found. Showing documents with {kind}: {shown}"


class DMS:
    def __init__(self, db_path: str | Path = DEFAULT_DB, embedder: Embedder | None = None,
                 use_model: bool = True, use_rules: bool = True, ocr_engine: str | None = None,
                 merchant_file: str | Path | None = None):
        self.store = Store(db_path)
        self.embedder = embedder or Embedder()
        self.use_model = use_model  # False = rules only (faster, no spaCy needed)
        self.use_rules = use_rules  # False = spaCy only, to compare the layers
        self.ocr_engine = ocr_engine  # "tesseract", "easyocr" or None for the default
        self.merchant_file = Path(merchant_file) if merchant_file else DEFAULT_LIST

    def merchant_list(self) -> MerchantList:
        """Known merchants for correcting OCR'd names: the list file plus every merchant
        name the user typed as a correction, so one correction helps later receipts."""
        known = MerchantList.load(self.merchant_file)
        for name in self.store.corrected_values("company"):
            known.add(name)
        return known

    @property
    def ner_mode(self) -> str:
        return next(m for m, flags in NER_MODES.items() if flags == (self.use_rules, self.use_model))

    @ner_mode.setter
    def ner_mode(self, mode: str) -> None:
        self.use_rules, self.use_model = NER_MODES[mode]

    # ---- ingest ----------------------------------------------------------

    def ingest(self, path: str | Path, text: str | None = None, method: str = "") -> int:
        """Extract text and entities from a file and store them. Returns the doc id."""
        if text is None:
            text, method = extract(path, self.ocr_engine)
        entities = extract_entities(text, use_model=self.use_model, use_rules=self.use_rules)
        doc_id = self.store.add_document(path, text, entities, method=method, ner_mode=self.ner_mode)
        self._embed_new_entities()
        return doc_id

    def ingest_folder(self, folder: str | Path) -> list[int]:
        files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in SUPPORTED_EXTS)
        return [self.ingest(p) for p in files]

    def rerun_ner(self) -> int:
        """Re-run NER on every stored document with the current mode (no new OCR).

        Entities are found before the old row is replaced, so if NER fails (e.g. the
        spaCy model is missing) the document and its corrections are kept as they were."""
        docs = [self.store.document(d["id"]) for d in self.store.documents()]
        for doc in docs:
            entities = extract_entities(doc["text"], use_model=self.use_model, use_rules=self.use_rules)
            edits = self.store.field_edits(doc["id"])  # keep the user's corrections
            # delete first: older rows may hold the same file under a relative path
            self.store.delete_document(doc["id"])
            new_id = self.store.add_document(doc["path"], doc["text"], entities,
                                             method=doc["method"], ner_mode=self.ner_mode)
            self.store.set_field_edits(new_id, edits)
            self._embed_new_entities()
        return len(self.store.documents())

    def _embed_new_entities(self) -> None:
        keys = self.store.keys_without_vectors()
        if keys:
            self.store.save_vectors(keys, self.embedder.encode([norm for norm, _ in keys]))

    # ---- search ----------------------------------------------------------

    def search(self, query: str, label: str | None = None, top_k: int = 3) -> SearchResult:
        q = normalise(query)
        if not q:
            return SearchResult(query, "none")

        # 1. exact / contains
        keys = self.store.entities_containing(q, label)
        if keys:
            return self._result(query, "exact", [(n, l, 1.0) for n, l in keys])

        # 2. fuzzy spelling
        candidates = self.store.distinct_entities(label)
        close = fuzzy_matches(q, sorted({n for n, _ in candidates}))
        if close:
            score = dict(close)
            terms = [(n, l, score[n] / 100) for n, l in candidates if n in score]
            return self._result(query, "fuzzy", terms)

        # 3. semantic similarity, restricted to the same kind of entity
        target = label or guess_label(query, use_model=self.use_model)
        keys, matrix = self.store.vectors(target)
        if keys:
            query_vec = self.embedder.encode([q])[0]
            min_score = SIMILAR_MIN_SCORE if target else UNTYPED_MIN_SCORE
            similar = semantic_matches(query_vec, keys, matrix, top_k=top_k, min_score=min_score)
            if not similar and target:
                similar = semantic_matches(query_vec, keys, matrix, top_k=1, min_score=-1.0)
            if similar:
                return self._result(query, "similar", [(n, l, s) for (n, l), s in similar])

        return SearchResult(query, "none")

    def _result(self, query: str, match_type: str, terms: list[tuple[str, str, float]]) -> SearchResult:
        terms = sorted(terms, key=lambda t: -t[2])
        score_of = {(n, l): s for n, l, s in terms}
        hits = []
        for doc_id, matched in self.store.documents_with(list(score_of)).items():
            doc = self.store.document(doc_id)
            hits.append(Hit(
                doc_id=doc_id, filename=doc["filename"], path=doc["path"], text=doc["text"],
                matched=matched, entities=self.store.entities(doc_id),
                score=max(score_of[(e.norm, e.label)] for e in matched),
            ))
        hits.sort(key=lambda h: (-h.score, h.doc_id))
        return SearchResult(query, match_type, terms, hits)
