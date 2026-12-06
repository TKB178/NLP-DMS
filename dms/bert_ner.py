"""DistilBERT fine-tuned to tag a receipt's key fields (SROIE: company, date, address, total).

Unlike dms/ner.py, nothing here is hand-written knowledge about receipts: the model
learns where the fields are from ~390 labelled SROIE receipts (scripts/finetune_distilbert.py).

How it works:
- The receipt is split into words. Each word gets one BIO tag:
  B-COMPANY = first word of the company name, I-COMPANY = a later word of it, O = none.
- DistilBERT splits words into sub-word tokens ("MUTIARA" -> "mu", "##tia", "##ra").
  Only a word's first token is trained and read; the rest are ignored.
- Receipts longer than one window (256 tokens) are read in overlapping windows; a
  word seen in two windows gets the average of its two predictions.

SROIE labels the *value* of each field, not where it is on the receipt, so
`bio_tags` first finds each value in the text (see "Training labels" below).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from dms.fields import amount

MODEL_DIR = Path(__file__).resolve().parent.parent / "models" / "distilbert-sroie"
BASE_MODEL = "distilbert-base-uncased"
FIELD_TYPES = ["COMPANY", "DATE", "ADDRESS", "TOTAL"]
LABELS = ["O"] + [f"{p}-{t}" for t in FIELD_TYPES for p in ("B", "I")]
LABEL_ID = {label: i for i, label in enumerate(LABELS)}
MAX_LENGTH = 256  # tokens per window: median receipt is ~240 tokens
STRIDE = 64       # tokens shared by consecutive windows


@dataclass(frozen=True)
class Span:
    label: str    # COMPANY, DATE, ADDRESS or TOTAL
    start: int    # character offsets into the text
    end: int
    score: float  # mean probability of the span's tags

    def text_in(self, text: str) -> str:
        return text[self.start:self.end]


def words_with_offsets(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", text)]


# --------------------------------------------------------------------------
# Training labels: find each SROIE value in the receipt text
# --------------------------------------------------------------------------

def _squashed(text: str) -> tuple[str, list[int]]:
    """Text without whitespace, upper-cased, plus each kept character's original offset."""
    keep = [(c.upper(), i) for i, c in enumerate(text) if not c.isspace()]
    return "".join(c for c, _ in keep), [i for _, i in keep]


def find_value(text: str, value: str, fuzzy_cutoff: float | None = None) -> tuple[int, int] | None:
    """Character span of `value` in `text`, ignoring whitespace and case.

    Line breaks and spacing differ between the label and the OCR text ("NO.53,JALAN"
    vs "NO. 53, JALAN"), so both are compared with whitespace removed. With
    `fuzzy_cutoff`, an almost-equal span (OCR slips) is accepted too.
    """
    flat, offsets = _squashed(text)
    target, _ = _squashed(value)
    if not target or not flat:
        return None
    i = flat.find(target)
    if i >= 0:
        return offsets[i], offsets[i + len(target) - 1] + 1
    if fuzzy_cutoff is None:
        return None
    from rapidfuzz import fuzz

    found = fuzz.partial_ratio_alignment(target, flat, score_cutoff=fuzzy_cutoff)
    if not found or found.dest_end <= found.dest_start:
        return None
    return offsets[found.dest_start], offsets[found.dest_end - 1] + 1


_AMOUNT_IN_TEXT = re.compile(r"\d[\d,]*\.\s?\d{2}(?!\d)")
_TOTAL_WORD = re.compile(r"\btotal\b|\bamount\s*due\b|\bnett?\b|\bgrand\b", re.I)
_SUB_TOTAL = re.compile(r"sub\s*-?\s*total", re.I)


def find_total(text: str, value: str) -> tuple[int, int] | None:
    """The total usually appears several times (TOTAL, CASH, ...): prefer a TOTAL line."""
    gold = amount(value)
    if gold is None:
        return None
    found = [m for m in _AMOUNT_IN_TEXT.finditer(text) if amount(m.group()) == gold]
    if not found:
        return None

    def line(m: re.Match) -> str:
        start = text.rfind("\n", 0, m.start()) + 1
        end = text.find("\n", m.end())
        return text[start: end if end != -1 else len(text)]

    on_total_line = [m for m in found if _TOTAL_WORD.search(line(m)) and not _SUB_TOTAL.search(line(m))]
    best = on_total_line[0] if on_total_line else found[-1]
    return best.span()


def label_spans(text: str, gold: dict) -> dict[str, tuple[int, int] | None]:
    """Where each labelled SROIE field is in the text (None = not found)."""
    spans = {}
    if gold.get("company", "").strip():
        spans["COMPANY"] = find_value(text, gold["company"], fuzzy_cutoff=90)
    if gold.get("date", "").strip():
        spans["DATE"] = find_value(text, gold["date"])
    if gold.get("address", "").strip():
        spans["ADDRESS"] = find_value(text, gold["address"], fuzzy_cutoff=85)
    if gold.get("total", "").strip():
        spans["TOTAL"] = find_total(text, gold["total"])
    return spans


def bio_tags(text: str, spans: dict[str, tuple[int, int] | None]) -> list[tuple[str, str]]:
    """(word, tag) for every word: words overlapping a field's span are tagged B-/I-<field>."""
    tags = []
    for word, start, end in words_with_offsets(text):
        tag = "O"
        for label, span in spans.items():
            if span and start < span[1] and end > span[0]:
                inside = tags and tags[-1][1] in (f"B-{label}", f"I-{label}") and start > span[0]
                tag = f"I-{label}" if inside else f"B-{label}"
                break
        tags.append((word, tag))
    return tags


# --------------------------------------------------------------------------
# Windows of tokens (training and prediction use the same code)
# --------------------------------------------------------------------------

def encode_windows(tokenizer, words: list[str], tags: list[str] | None = None,
                   max_length: int = MAX_LENGTH, stride: int = STRIDE) -> list[dict]:
    """Tokenise one receipt into overlapping windows.

    Each window: input_ids, attention_mask, word_ids (which word each token came
    from; None for [CLS]/[SEP]) and, when tags are given, labels (-100 = ignored).
    """
    enc = tokenizer(words, is_split_into_words=True, truncation=True, max_length=max_length,
                    stride=stride, return_overflowing_tokens=True)
    windows = []
    for w in range(len(enc["input_ids"])):
        word_ids = enc.word_ids(w)
        window = {"input_ids": enc["input_ids"][w], "attention_mask": enc["attention_mask"][w],
                  "word_ids": word_ids}
        if tags is not None:
            labels, previous = [], None
            for wid in word_ids:
                first_token = wid is not None and wid != previous
                labels.append(LABEL_ID[tags[wid]] if first_token else -100)
                previous = wid
            window["labels"] = labels
        windows.append(window)
    return windows


def pad_batch(windows: list[dict], pad_id: int) -> dict:
    """Pad a list of windows to the longest one, as torch tensors."""
    import torch

    width = max(len(w["input_ids"]) for w in windows)
    batch = {
        "input_ids": [w["input_ids"] + [pad_id] * (width - len(w["input_ids"])) for w in windows],
        "attention_mask": [w["attention_mask"] + [0] * (width - len(w["attention_mask"])) for w in windows],
    }
    if "labels" in windows[0]:
        batch["labels"] = [w["labels"] + [-100] * (width - len(w["labels"])) for w in windows]
    return {k: torch.tensor(v) for k, v in batch.items()}


# --------------------------------------------------------------------------
# Prediction
# --------------------------------------------------------------------------

class BertNER:
    def __init__(self, model_dir: str | Path = MODEL_DIR):
        import torch
        from transformers import AutoModelForTokenClassification, AutoTokenizer

        self.tokenizer = AutoTokenizer.from_pretrained(model_dir)
        self.model = AutoModelForTokenClassification.from_pretrained(model_dir).eval()
        self._torch = torch

    def word_probabilities(self, words: list[str]) -> np.ndarray:
        """(number of words, number of labels) probabilities, averaged over windows."""
        if not words:
            return np.zeros((0, len(LABELS)), dtype=np.float32)
        windows = encode_windows(self.tokenizer, words)
        with self._torch.no_grad():
            logits = self.model(**pad_batch(windows, self.tokenizer.pad_token_id)).logits
        probs = self._torch.softmax(logits, dim=-1).numpy()
        total = np.zeros((len(words), len(LABELS)), dtype=np.float32)
        seen = np.zeros(len(words), dtype=np.float32)
        for w, window in enumerate(windows):
            previous = None
            for t, wid in enumerate(window["word_ids"]):
                if wid is not None and wid != previous:  # a word's first token
                    total[wid] += probs[w, t]
                    seen[wid] += 1
                previous = wid
        return total / np.maximum(seen, 1)[:, None]

    def spans(self, text: str) -> list[Span]:
        """Every predicted field span, in text order."""
        words = words_with_offsets(text)
        probs = self.word_probabilities([w for w, _, _ in words])
        spans, current = [], None  # current: [label, start, end, scores]
        for (_, start, end), p in zip(words, probs):
            tag, score = LABELS[int(p.argmax())], float(p.max())
            if tag == "O":
                current = _close(current, spans)
                continue
            prefix, kind = tag.split("-", 1)
            if prefix == "B" or current is None or current[0] != kind:  # a stray I- starts a span too
                _close(current, spans)
                current = [kind, start, end, [score]]
            else:
                current[2] = end
                current[3].append(score)
        _close(current, spans)
        return spans

    def fields(self, text: str) -> dict[str, str | None]:
        """The most confident span of each field type, as text."""
        best: dict[str, Span] = {}
        for span in self.spans(text):
            if span.label not in best or span.score > best[span.label].score:
                best[span.label] = span
        return {t.lower(): (best[t].text_in(text) if t in best else None) for t in FIELD_TYPES}


def _close(current, spans: list[Span]):
    if current:
        spans.append(Span(current[0], current[1], current[2], float(np.mean(current[3]))))
    return None


@lru_cache(maxsize=1)
def load(model_dir: str | Path = MODEL_DIR) -> BertNER:
    return BertNER(model_dir)
