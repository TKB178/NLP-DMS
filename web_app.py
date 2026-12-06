"""Thermal: a second web front end for the receipt & invoice DMS.

The Streamlit app (app.py) is the main UI. This is an alternative: a hand-built page
(web/index.html, web/styles.css, web/app.js) talking to a small JSON API, both served
by Tornado. Tornado is already installed as part of Streamlit, so nothing new is needed.

Both front ends call the same `dms` package and, by default, use the same database
(data/dms.sqlite3). Use --db (or the DMS_DB environment variable) for another database file.

Run:  .venv\\Scripts\\python web_app.py            then open http://localhost:8600
      .venv\\Scripts\\python web_app.py --port 8700 --db data\\demo.sqlite3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import mimetypes
import os
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import tornado.web

from dms.bert_ner import MODEL_DIR as BERT_DIR
from dms.extract import IMAGE_EXTS, SUPPORTED_EXTS, ocr_engine, tesseract_cmd
from dms.fields import amount, receipt_fields
from dms.highlight import COLOURS
from dms.ner import LABELS, Entity, extract_entities, guess_label, normalise
from dms.pipeline import DEFAULT_DB, DMS, NER_MODES

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
UPLOADS = ROOT / "data" / "uploads"
SAMPLES = ROOT / "data" / "samples"
RESULTS = ROOT / "results"

# Windows can map .js to text/plain in the registry; browsers then refuse to run the page's script.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

NER_MODE_NAMES = {"hybrid": "Hybrid (rules + spaCy)", "rules": "Rules only", "model": "spaCy model only"}
OCR_NAMES = {"tesseract": "Tesseract", "easyocr": "EasyOCR"}
KEY_FIELDS = ["company", "date", "total", "location"]
ORBIT_SIZE = 9  # entities drawn around the query in the similarity orbit

VARIANT_NAMES = {"rules": "Rules", "model": "spaCy model", "hybrid": "Hybrid", "distilbert": "DistilBERT"}
RUN_SOURCES = {"gold": "Gold text (no OCR)", "tesseract": "Tesseract OCR", "easyocr": "EasyOCR",
               "baseline": "Baseline, gold text"}


# ---- the DMS, used from one worker thread ------------------------------------
# OCR, NER and embeddings are slow and the SQLite connection is shared, so every call
# into the DMS runs on a single worker thread: one at a time, without blocking the server.

WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="dms")
dms: DMS | None = None
settings = {"ocr": "tesseract", "ner": "hybrid", "fix_merchants": True}
_bert = None


def run(fn, *args, **kwargs):
    return asyncio.get_running_loop().run_in_executor(WORKER, partial(fn, *args, **kwargs))


def init_dms(db_path: str | Path) -> DMS:
    global dms
    dms = DMS(db_path)
    settings["ocr"] = ocr_engine()
    dms.ocr_engine, dms.ner_mode = settings["ocr"], settings["ner"]
    return dms


def warm_up() -> None:
    """Load spaCy and the sentence-embedding model now, so the first search is quick."""
    try:
        extract_entities("Kuala Lumpur", use_model=True)
        dms.embedder.encode(["Kuala Lumpur"])
    except Exception as error:  # a missing model shows up again, with its message, when used
        print(f"Warm-up skipped: {error}")


def merchants():
    return dms.merchant_list() if settings["fix_merchants"] else None


# ---- turning DMS data into JSON ------------------------------------------------

def entity_json(e: Entity) -> dict:
    return {"text": e.text, "label": e.label, "start": e.start, "end": e.end, "source": e.source,
            "role": e.role}


def segments(text: str, matched: list[Entity], entities: list[Entity]) -> list[dict]:
    """The text cut into plain runs and entity runs, for highlighting on the page.
    Same rules as dms/highlight.py: matched entities win, overlapping entities are skipped."""
    matched_spans = {(e.start, e.end) for e in matched}
    spans = {(e.start, e.end): e for e in entities}
    spans.update({(e.start, e.end): e for e in matched})
    out, pos = [], 0
    for (start, end), ent in sorted(spans.items()):
        if start < pos:
            continue
        if start > pos:
            out.append({"t": text[pos:start]})
        out.append({"t": text[start:end], "label": ent.label, "source": ent.source,
                    "match": (start, end) in matched_spans})
        pos = end
    if pos < len(text):
        out.append({"t": text[pos:]})
    return out


def parse_date(value: str | None) -> str | None:
    """A receipt date in any common format -> 'YYYY-MM-DD' for sorting, or None."""
    if not value:
        return None
    from dateutil import parser

    try:
        return parser.parse(value, dayfirst=True).date().isoformat()
    except (ValueError, OverflowError):
        return None


def document_json(doc_id: int, matched: list[Entity] = (), known=None, full: bool = True) -> dict | None:
    row = dms.store.document(doc_id)
    if row is None:
        return None
    text, ents = row["text"], dms.store.entities(doc_id)
    fields = receipt_fields(text, ents, known)
    edits = dms.store.field_edits(doc_id)
    fields.update(edits)
    if "company" in edits:
        fields["company_as_read"] = None  # the user's name wins over the known-merchant match
    path = Path(row["path"])
    suffix = path.suffix.lower()
    kind = "image" if suffix in IMAGE_EXTS else "pdf" if suffix == ".pdf" else "text"
    out = {
        "id": doc_id, "filename": row["filename"], "method": row["method"] or "unknown",
        "ner_mode": row["ner_mode"], "ner_mode_name": NER_MODE_NAMES.get(row["ner_mode"], "unknown"),
        "added_at": row["added_at"], "kind": kind, "has_original": kind != "text" and path.exists(),
        "fields": {f: fields.get(f) for f in KEY_FIELDS}, "company_as_read": fields.get("company_as_read"),
        "edited": sorted(edits), "n_entities": len(ents), "n_chars": len(text),
        "label_counts": dict(Counter(e.label for e in ents)),
        "total_value": amount(fields["total"]) if fields.get("total") else None,
        "date_iso": parse_date(fields.get("date")),
    }
    if full:
        out["text"] = text
        out["entities"] = [entity_json(e) for e in ents]
        out["segments"] = segments(text, list(matched), ents)
    return out


def documents_json() -> list[dict]:
    known = merchants()
    return [document_json(d["id"], known=known, full=False) for d in dms.store.documents()]


def status_json() -> dict:
    return {
        "n_docs": len(dms.store.documents()),
        "settings": dict(settings),
        "ocr_names": OCR_NAMES, "ner_mode_names": NER_MODE_NAMES,
        "has_tesseract": tesseract_cmd() is not None,
        "has_samples": SAMPLES.exists(),
        "has_bert": (BERT_DIR / "config.json").exists(),
        "known_merchants": len(dms.merchant_list()),
        "labels": LABELS, "colours": COLOURS,
        "extensions": sorted(SUPPORTED_EXTS),
    }


def orbit(query: str, label: str | None, match_type: str) -> list[dict]:
    """The entities nearest the query, by the measure the search step used:
    spelling for fuzzy matches, meaning for similar ones. Drawn around the query on the page."""
    q = normalise(query)
    if match_type == "fuzzy":
        from rapidfuzz import fuzz, process

        candidates = dms.store.distinct_entities(label)
        names = sorted({n for n, _ in candidates})
        label_of = dict(candidates)
        found = process.extract(q, names, scorer=fuzz.ratio, limit=ORBIT_SIZE)
        return [{"entity": n, "label": label_of[n], "score": s / 100} for n, s, _ in found]
    if match_type in ("similar", "none"):
        target = label or guess_label(query, use_model=dms.use_model)
        keys, matrix = dms.store.vectors(target)
        if not keys:
            return []
        scores = matrix @ dms.embedder.encode([q])[0]
        best = scores.argsort()[::-1][:ORBIT_SIZE]
        return [{"entity": keys[i][0], "label": keys[i][1], "score": float(scores[i])} for i in best]
    return []


def search_json(query: str, label: str | None) -> dict:
    result = dms.search(query, label)
    known = merchants()
    hits = []
    for hit in result.hits:
        doc = document_json(hit.doc_id, hit.matched, known)
        if doc:
            doc["score"] = hit.score
            doc["matched"] = sorted({e.text for e in hit.matched})
            hits.append(doc)
    guessed = None
    if result.match_type in ("similar", "none"):
        guessed = label or guess_label(query, use_model=dms.use_model)
    return {
        "query": query, "label": label, "match_type": result.match_type, "message": result.message,
        "guessed_label": guessed,
        "terms": [{"entity": t, "label": l, "score": float(s)} for t, l, s in result.terms],
        "orbit": orbit(query, label, result.match_type),
        "hits": hits,
    }


def typed_amount(value: str) -> float | None:
    """A total as a person types it: '302.10', 'RM 1,302.1', '302' -> a number; anything else -> None."""
    plain = re.sub(r"(?i)rm|,|\s", "", value)
    try:
        return round(float(plain), 2) if plain else None
    except ValueError:
        return amount(value)


def save_fields(doc_id: int, new: dict) -> dict:
    """Store the user's corrections to a document's key fields (only real changes)."""
    row = dms.store.document(doc_id)
    if row is None:
        raise tornado.web.HTTPError(404, reason="No such document")
    new = {f: str(new.get(f) or "").strip() for f in KEY_FIELDS}
    if new["total"]:
        value = typed_amount(new["total"])
        if value is None:
            raise tornado.web.HTTPError(400, reason="Total must be an amount such as 42.19.")
        new["total"] = f"{value:.2f}"
    auto = receipt_fields(row["text"], dms.store.entities(doc_id), merchants())
    dms.store.set_field_edits(doc_id, {f: v for f, v in new.items() if v and v != (auto[f] or "")})
    return document_json(doc_id, known=merchants())


def ingest_upload(filename: str, body: bytes) -> dict:
    UPLOADS.mkdir(parents=True, exist_ok=True)
    path = UPLOADS / Path(filename).name  # never a path the browser chose
    path.write_bytes(body)
    doc_id = dms.ingest(path)
    return document_json(doc_id, known=merchants(), full=False)


def bert_json(doc_id: int) -> dict:
    global _bert
    row = dms.store.document(doc_id)
    if row is None:
        raise tornado.web.HTTPError(404, reason="No such document")
    if _bert is None:
        from dms import bert_ner

        _bert = bert_ner.load()
    return _bert.fields(row["text"])


def original_bytes(doc_id: int) -> tuple[bytes, str]:
    """The uploaded file as the browser can show it: images as they are, a PDF's first page as PNG."""
    row = dms.store.document(doc_id)
    if row is None:
        raise tornado.web.HTTPError(404, reason="No such document")
    path = Path(row["path"])
    suffix = path.suffix.lower()
    if not path.exists() or suffix == ".txt":
        raise tornado.web.HTTPError(404, reason="The original file is not on disk")
    if suffix == ".pdf":
        import pymupdf

        with pymupdf.open(path) as pdf:
            return pdf[0].get_pixmap(dpi=110).tobytes("png"), "image/png"
    if suffix in (".tif", ".tiff", ".bmp"):  # not every browser shows these: convert
        from io import BytesIO

        from PIL import Image

        buffer = BytesIO()
        Image.open(path).convert("RGB").save(buffer, "PNG")
        return buffer.getvalue(), "image/png"
    return path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream"


# ---- evaluation results ---------------------------------------------------------

def eval_runs() -> list[str]:
    return sorted(p.stem.removeprefix("metrics_") for p in RESULTS.glob("metrics_*.json"))


def run_title(name: str) -> str:
    """'tesseract_test' -> 'Tesseract OCR · test split · 188 receipts' (as in app.py)."""
    prefix = []
    if name.startswith("distilbert_"):
        prefix, name_rest = ["DistilBERT vs rules"], name.removeprefix("distilbert_")
    else:
        name_rest = name
    source, _, split = name_rest.partition("_")
    parts = prefix + [RUN_SOURCES.get(source, source)]
    if split.startswith(("dev", "test")):
        parts.append(f"{split.split('_')[0]} split")
    if name.endswith("_merchants"):
        parts.append("merchant names corrected")
    summary = RESULTS / f"summary_{name}.md"
    if summary.exists():
        count = re.search(r"(\d+) receipts", summary.read_text(encoding="utf-8").splitlines()[0])
        if count:
            parts.append(f"{count.group(1)} receipts")
    return " · ".join(parts)


def eval_json(run_name: str) -> dict:
    if run_name not in eval_runs():
        raise tornado.web.HTTPError(404, reason="No such evaluation run")
    data = json.loads((RESULTS / f"metrics_{run_name}.json").read_text(encoding="utf-8"))
    variants = {k: v for k, v in data.items()
                if isinstance(v, dict) and any(isinstance(x, dict) and "f1" in x for x in v.values())}
    if not variants:  # a single-variant file
        variants = {"model": data}
    fields, overall = [], []
    for key, values in variants.items():
        name = VARIANT_NAMES.get(key, key.replace("_", " ").title())
        for field, m in values.items():
            if isinstance(m, dict) and "f1" in m:
                fields.append({"variant": name, "key": key, "field": field, "precision": m["precision"],
                               "recall": m["recall"], "f1": m["f1"], "labelled": m.get("labelled"),
                               "predicted": m.get("predicted"), "correct": m.get("correct")})
        overall.append({"variant": name, "key": key,
                        "macro_f1": values.get("macro_f1", values.get("macro_f1_company_date_total")),
                        "ms_per_receipt": values.get("ms_per_receipt"),
                        "company_near_match_recall": values.get("company_near_match_recall")})

    import csv

    errors: dict[str, list[dict]] = {}
    shared = RESULTS / f"errors_{run_name}.csv"
    if shared.exists():  # scripts/evaluate_distilbert.py: one file with a variant column
        with shared.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                errors.setdefault(row.pop("variant"), []).append(row)
    else:  # scripts/evaluate.py: one file per variant
        for key in variants:
            path = RESULTS / f"errors_{run_name}_{key}.csv"
            if path.exists():
                with path.open(encoding="utf-8", newline="") as f:
                    errors[key] = list(csv.DictReader(f))
    return {"run": run_name, "title": run_title(run_name), "is_bert": run_name.startswith("distilbert_"),
            "fields": fields, "overall": overall, "errors": errors}


# ---- HTTP handlers ---------------------------------------------------------------

class Api(tornado.web.RequestHandler):
    def set_default_headers(self):
        self.set_header("Cache-Control", "no-store")

    def body_json(self) -> dict:
        try:
            return json.loads(self.request.body or b"{}")
        except json.JSONDecodeError:
            raise tornado.web.HTTPError(400, reason="Body is not JSON")

    def write_json(self, data) -> None:
        self.set_header("Content-Type", "application/json; charset=utf-8")
        self.finish(json.dumps(data, ensure_ascii=False))

    def write_error(self, status_code: int, **kwargs) -> None:
        reason = self._reason
        if "exc_info" in kwargs and not isinstance(kwargs["exc_info"][1], tornado.web.HTTPError):
            error = kwargs["exc_info"][1]
            reason = str(error) or type(error).__name__
        self.write_json({"error": reason})


class StatusHandler(Api):
    async def get(self):
        self.write_json(await run(status_json))


class SettingsHandler(Api):
    async def post(self):
        new = self.body_json()

        def apply():
            if new.get("ocr") in OCR_NAMES:
                settings["ocr"] = new["ocr"]
                if settings["ocr"] == "tesseract" and tesseract_cmd() is None:
                    settings["ocr"] = "easyocr"
            if new.get("ner") in NER_MODES:
                settings["ner"] = new["ner"]
            if "fix_merchants" in new:
                settings["fix_merchants"] = bool(new["fix_merchants"])
            dms.ocr_engine, dms.ner_mode = settings["ocr"], settings["ner"]
            return status_json()

        self.write_json(await run(apply))


class DocumentsHandler(Api):
    async def get(self):
        self.write_json(await run(documents_json))

    async def delete(self):  # clear everything; the page asks first
        self.write_json({"deleted": await run(dms.store.clear)})


class DocumentHandler(Api):
    async def get(self, doc_id):
        doc = await run(lambda: document_json(int(doc_id), known=merchants()))
        if doc is None:
            raise tornado.web.HTTPError(404, reason="No such document")
        self.write_json(doc)

    async def delete(self, doc_id):
        await run(dms.store.delete_document, int(doc_id))
        self.write_json({"deleted": int(doc_id)})


class FieldsHandler(Api):
    async def post(self, doc_id):
        self.write_json(await run(save_fields, int(doc_id), self.body_json()))


class OriginalHandler(Api):
    async def get(self, doc_id):
        data, content_type = await run(original_bytes, int(doc_id))
        self.set_header("Content-Type", content_type)
        self.finish(data)


class BertHandler(Api):
    async def get(self, doc_id):
        self.write_json(await run(bert_json, int(doc_id)))


class SearchHandler(Api):
    async def get(self):
        query = self.get_argument("q", "").strip()
        label = self.get_argument("label", "") or None
        if label and label not in LABELS:
            raise tornado.web.HTTPError(400, reason="Unknown entity type")
        if not query:
            raise tornado.web.HTTPError(400, reason="Type something to search for")
        self.write_json(await run(search_json, query, label))


class UploadHandler(Api):
    async def post(self):
        files = self.request.files.get("file", [])
        if not files:
            raise tornado.web.HTTPError(400, reason="No file was sent")
        added, failed = [], []
        for f in files:
            name = Path(f["filename"]).name
            if Path(name).suffix.lower() not in SUPPORTED_EXTS:
                failed.append({"name": name, "error": "Unsupported file type"})
                continue
            try:
                added.append(await run(ingest_upload, name, f["body"]))
            except Exception as error:  # one unreadable file should not stop the rest
                failed.append({"name": name, "error": str(error) or type(error).__name__})
        self.write_json({"added": added, "failed": failed})


class SamplesHandler(Api):
    async def post(self):
        ids = await run(dms.ingest_folder, SAMPLES)
        known = await run(merchants)
        self.write_json({"added": [await run(document_json, i, (), known, False) for i in ids], "failed": []})


class RerunHandler(Api):
    async def post(self):
        self.write_json({"documents": await run(dms.rerun_ner)})


class EvalListHandler(Api):
    async def get(self):
        runs = eval_runs()
        default = "tesseract_test" if "tesseract_test" in runs else (runs[0] if runs else None)
        self.write_json({"runs": [{"name": r, "title": run_title(r)} for r in runs], "default": default})


class EvalHandler(Api):
    async def get(self, run_name):
        self.write_json(await run(eval_json, run_name))


class PageHandler(tornado.web.StaticFileHandler):
    def set_extra_headers(self, path):
        self.set_header("Cache-Control", "no-cache")  # always the latest page during a demo


def make_app() -> tornado.web.Application:
    return tornado.web.Application([
        (r"/api/status", StatusHandler),
        (r"/api/settings", SettingsHandler),
        (r"/api/search", SearchHandler),
        (r"/api/documents", DocumentsHandler),
        (r"/api/documents/(\d+)", DocumentHandler),
        (r"/api/documents/(\d+)/fields", FieldsHandler),
        (r"/api/documents/(\d+)/original", OriginalHandler),
        (r"/api/documents/(\d+)/bert", BertHandler),
        (r"/api/upload", UploadHandler),
        (r"/api/samples", SamplesHandler),
        (r"/api/rerun", RerunHandler),
        (r"/api/eval", EvalListHandler),
        (r"/api/eval/([A-Za-z0-9_]+)", EvalHandler),
        (r"/(.*)", PageHandler, {"path": str(WEB), "default_filename": "index.html"}),
    ], static_hash_cache=False)  # re-hash files on each request, so an edited page is never served stale


async def main(port: int, db_path: str) -> None:
    init_dms(db_path)
    make_app().listen(port, address="127.0.0.1")  # this computer only
    print(f"Thermal is running on http://localhost:{port}  (database: {db_path})")
    # Off the DMS worker, so the page and the document list don't wait for the models to load.
    threading.Thread(target=warm_up, daemon=True).start()
    await asyncio.Event().wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Thermal web UI for the receipt DMS")
    parser.add_argument("--port", type=int, default=8600)
    parser.add_argument("--db", default=os.environ.get("DMS_DB") or str(DEFAULT_DB),
                        help="SQLite database file (default: data/dms.sqlite3, shared with the Streamlit app)")
    args = parser.parse_args()
    asyncio.run(main(args.port, args.db))
