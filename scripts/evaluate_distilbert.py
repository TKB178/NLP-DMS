"""Score the fine-tuned DistilBERT on the held-out SROIE test split, next to the rules.

Same receipts and the same field comparisons as scripts/evaluate.py:
  company, date, total   exact match after normalisation
  address                DistilBERT only: >= 90% similar to the labelled address
  location               rules only (as in evaluate.py): a found place is in the address

Address and location measure different things, so the comparable score is the
macro F1 over company, date and total.

Variants:
  rules       dms/ner.py rules + dms/fields.py (the current system)
  distilbert  the fine-tuned model alone

Usage:
  python scripts/evaluate_distilbert.py                      # dataset OCR text
  python scripts/evaluate_distilbert.py --ocr tesseract      # our OCR (cached text)
Writes results/summary_distilbert_<ocr>_test.md, metrics_distilbert_<ocr>_test.json and
errors_distilbert_<ocr>_test.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dms.bert_ner import BertNER  # noqa: E402
from dms.fields import receipt_fields  # noqa: E402
from dms.ner import extract_entities  # noqa: E402
from evaluate import SROIE, gold_text, is_correct, is_near, ocr_text  # noqa: E402

RESULTS = ROOT / "results"
SHARED = ["company", "date", "total"]


def prf(c: dict) -> dict:
    p = c["correct"] / c["predicted"] if c["predicted"] else 0.0
    r = c["correct"] / c["labelled"] if c["labelled"] else 0.0
    return {"precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0, **c}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ocr", choices=["gold", "tesseract", "easyocr"], default="gold")
    parser.add_argument("--split", choices=["test", "val"], default="test")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()

    ids = sorted(p.stem for p in (SROIE / "key").glob("*.json"))
    cut = round(len(ids) * 0.7)
    ids = (ids[cut:] if args.split == "test" else ids[:cut][388:])[: args.limit]
    get_text = gold_text if args.ocr == "gold" else (lambda rid: ocr_text(rid, args.ocr))
    ner = BertNER()

    variants = ["rules", "distilbert"]
    fields_of = {"rules": SHARED + ["location"], "distilbert": SHARED + ["address"]}
    counts = {v: {f: {"labelled": 0, "predicted": 0, "correct": 0} for f in fields_of[v]} for v in variants}
    near = {v: 0 for v in variants}
    seconds = {"rules": 0.0, "distilbert": 0.0}
    errors = []
    for n, rid in enumerate(ids, 1):
        gold = json.loads((SROIE / "key" / f"{rid}.json").read_text(encoding="utf-8", errors="replace"))
        text = get_text(rid)
        t0 = time.perf_counter()
        rules = receipt_fields(text, extract_entities(text, use_model=False))
        t1 = time.perf_counter()
        bert = ner.fields(text)
        t2 = time.perf_counter()
        seconds["rules"] += t1 - t0
        seconds["distilbert"] += t2 - t1
        found = {"rules": rules, "distilbert": bert}

        for v in variants:
            for f in fields_of[v]:
                expected = gold.get("address" if f == "location" else f, "").strip()
                if not expected:
                    continue
                predicted = found[v][f]
                ok = is_near(predicted, expected) if f == "address" else is_correct(f, predicted, gold)
                c = counts[v][f]
                c["labelled"] += 1
                c["predicted"] += predicted is not None
                c["correct"] += ok
                if f == "company":
                    near[v] += is_near(predicted, expected)
                if not ok:
                    errors.append([rid, v, f, expected, predicted or ""])
        if n % 25 == 0:
            print(f"  {n}/{len(ids)}", flush=True)

    metrics = {}
    name = f"distilbert_{args.ocr}_{args.split}" + (f"_{args.limit}" if args.limit else "")
    lines = [f"# DistilBERT vs rules - {args.ocr} text, {args.split} split, {len(ids)} receipts\n",
             "| Variant | Field | Precision | Recall | F1 |", "|---|---|---|---|---|"]
    for v in variants:
        metrics[v] = {f: prf(c) for f, c in counts[v].items()}
        metrics[v]["macro_f1_company_date_total"] = sum(metrics[v][f]["f1"] for f in SHARED) / len(SHARED)
        metrics[v]["company_near_match_recall"] = near[v] / counts[v]["company"]["labelled"]
        for f in fields_of[v]:
            m = metrics[v][f]
            lines.append(f"| {v} | {f} | {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} |")
        lines.append(f"| **{v}** | **macro F1 (company, date, total)** | | | "
                     f"**{metrics[v]['macro_f1_company_date_total']:.3f}** |")
    lines.append("\n| Variant | Company near-match recall (>=90% similar) | ms / receipt |\n|---|---|---|")
    for v in variants:
        metrics[v]["ms_per_receipt"] = 1000 * seconds[v] / len(ids)
        lines.append(f"| {v} | {metrics[v]['company_near_match_recall']:.3f} | {metrics[v]['ms_per_receipt']:.1f} |")

    RESULTS.mkdir(exist_ok=True)
    summary = "\n".join(lines) + "\n"
    (RESULTS / f"summary_{name}.md").write_text(summary, encoding="utf-8")
    (RESULTS / f"metrics_{name}.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    with open(RESULTS / f"errors_{name}.csv", "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows([["id", "variant", "field", "expected", "predicted"], *errors])
    print(summary)


if __name__ == "__main__":
    main()
