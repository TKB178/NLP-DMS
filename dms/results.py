"""Read the SROIE evaluation outputs in results/ for the two UIs (app.py and web_app.py).

scripts/evaluate.py writes, per run, metrics_<run>.json, summary_<run>.md and one
errors_<run>_<variant>.csv per NER variant. scripts/evaluate_distilbert.py writes the
same metrics and summary files but a single errors_<run>.csv with a "variant" column.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"

VARIANT_NAMES = {"rules": "Rules", "model": "spaCy model", "hybrid": "Hybrid", "distilbert": "DistilBERT"}
RUN_SOURCES = {"gold": "Gold text (no OCR)", "tesseract": "Tesseract OCR", "easyocr": "EasyOCR",
               "baseline": "Baseline, gold text"}


def runs() -> list[str]:
    """Names of the evaluation runs, e.g. 'tesseract_test', 'distilbert_gold_test'."""
    return sorted(p.stem.removeprefix("metrics_") for p in RESULTS.glob("metrics_*.json"))


def is_bert_run(name: str) -> bool:
    return name.startswith("distilbert_")


def variant_name(key: str) -> str:
    return VARIANT_NAMES.get(key, key.replace("_", " ").title())


def run_title(name: str) -> str:
    """'tesseract_test' -> 'Tesseract OCR · test split · 188 receipts'.
    'distilbert_gold_test' -> 'DistilBERT vs rules · Gold text (no OCR) · test split · 188 receipts'."""
    prefix = []
    if is_bert_run(name):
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


def metrics(name: str) -> tuple[list[dict], list[dict]]:
    """(one row per variant and field, one row per variant) from metrics_<name>.json."""
    data = json.loads((RESULTS / f"metrics_{name}.json").read_text(encoding="utf-8"))
    variants = {k: v for k, v in data.items()
                if isinstance(v, dict) and any(isinstance(x, dict) and "f1" in x for x in v.values())}
    if not variants:  # a single-variant file
        variants = {"model": data}
    fields, overall = [], []
    for key, values in variants.items():
        name_ = variant_name(key)
        for field, m in values.items():
            if isinstance(m, dict) and "f1" in m:
                fields.append({"variant": name_, "key": key, "field": field, "precision": m["precision"],
                               "recall": m["recall"], "f1": m["f1"], "labelled": m.get("labelled"),
                               "predicted": m.get("predicted"), "correct": m.get("correct")})
        # scripts/evaluate_distilbert.py averages company, date and total only
        overall.append({"variant": name_, "key": key,
                        "macro_f1": values.get("macro_f1", values.get("macro_f1_company_date_total")),
                        "ms_per_receipt": values.get("ms_per_receipt"),
                        "company_near_match_recall": values.get("company_near_match_recall")})
    return fields, overall


def errors(name: str, variant_keys) -> dict[str, list[dict]]:
    """The error list of each variant of a run: {variant key: [row, ...]}."""
    found: dict[str, list[dict]] = {}
    shared = RESULTS / f"errors_{name}.csv"
    if shared.exists():  # scripts/evaluate_distilbert.py: one file with a variant column
        with shared.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                found.setdefault(row.pop("variant"), []).append(row)
    else:  # scripts/evaluate.py: one file per variant
        for key in variant_keys:
            path = RESULTS / f"errors_{name}_{key}.csv"
            if path.exists():
                with path.open(encoding="utf-8", newline="") as f:
                    found[key] = list(csv.DictReader(f))
    return found
