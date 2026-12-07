"""Evaluate the NER on ICDAR 2019 SROIE (626 labelled Malaysian receipts).

For every receipt:  text -> entities -> key fields (dms/fields.py), compared with
the labels in data/sroie/data/key/*.json:

  company, date, total   exact match after normalisation (as in the SROIE task)
  location               a LOC entity found appears in the labelled address

Three NER variants are compared: rules only, spaCy model only, hybrid (both).
Text sources: "gold" = the dataset's own OCR text (isolates NER quality), or
"tesseract" / "easyocr" = our OCR on the images (the real end-to-end pipeline).

--merchants also corrects company names against the known-merchant list
(dms/merchants.py). The list holds dev-split labels only: on the test split it is
data/merchants.txt as the app uses it; on the dev split each receipt's own label is
left out of the list while that receipt is scored, so it can't simply look itself up.

Usage:
  python scripts/evaluate.py                          # gold text, dev split
  python scripts/evaluate.py --ocr easyocr --limit 100
  python scripts/evaluate.py --split test --ocr tesseract --merchants
Writes results/summary_<run>.md, results/metrics_<run>.json and results/errors_<run>_<variant>.csv,
where <run> is <ocr>_<split>, plus _<limit> with --limit and _merchants with --merchants
(e.g. tesseract_test_merchants).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dms.extract import group_into_lines, ocr_image  # noqa: E402
from dms.fields import amount, receipt_fields, typed_amount  # noqa: E402
from dms.merchants import MerchantList  # noqa: E402
from dms.ner import extract_entities, normalise  # noqa: E402

SROIE = ROOT / "data" / "sroie" / "data"
CACHE = ROOT / "data" / "sroie_cache"
RESULTS = ROOT / "results"
VARIANTS = {"rules": dict(use_rules=True, use_model=False),
            "model": dict(use_rules=False, use_model=True),
            "hybrid": dict(use_rules=True, use_model=True)}
FIELDS = ["company", "date", "total", "location"]


# ---- loading ---------------------------------------------------------------

def gold_text(receipt_id: str) -> str:
    """Rebuild receipt lines from the dataset's OCR boxes (x1,y1,...,x4,y4,text)."""
    results = []
    raw = (SROIE / "box" / f"{receipt_id}.csv").read_text(encoding="utf-8", errors="replace")
    for row in raw.splitlines():
        parts = row.split(",", 8)
        if len(parts) < 9 or not parts[8].strip():
            continue
        xy = list(map(float, parts[:8]))
        box = [(xy[0], xy[1]), (xy[2], xy[3]), (xy[4], xy[5]), (xy[6], xy[7])]
        results.append((box, parts[8].strip(), 1.0))
    return group_into_lines(results)


def ocr_text(receipt_id: str, engine: str) -> str:
    """Our OCR on the receipt image, cached per engine (OCR is the slow part)."""
    cached = CACHE / engine / f"{receipt_id}.txt"
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    text = ocr_image(str(SROIE / "img" / f"{receipt_id}.jpg"), engine=engine)
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(text, encoding="utf-8")
    return text


# ---- comparing -------------------------------------------------------------

_MONTH = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def parse_date(text: str | None):
    """'25/12/2018', '5-3-18', '2018-12-25', '25 Dec 2018' -> (2018, 12, 25)"""
    if not text:
        return None
    t = text.lower()
    m = re.search(r"(\d{4})[/\-.](\d{1,2})[/\-.](\d{1,2})", t)
    if m:
        return int(m[1]), int(m[2]), int(m[3])
    m = re.search(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", t)
    if m:
        y = int(m[3])
        return (y + 2000 if y < 100 else y), int(m[2]), int(m[1])
    m = re.search(r"(\d{1,2})[\s\-]*([a-z]{3})[a-z]*[\s\-,]*(\d{2,4})", t)
    if m and m[2] in _MONTH:
        y = int(m[3])
        return (y + 2000 if y < 100 else y), _MONTH[m[2]], int(m[1])
    return None


def squash(text: str | None) -> str:
    return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def is_near(predicted: str | None, gold: str) -> bool:
    """Company names within ~1-3 OCR character slips ("SDN BND" vs "SDN BHD")."""
    from rapidfuzz import fuzz

    return predicted is not None and fuzz.ratio(squash(predicted), squash(gold)) >= 90


def is_correct(field: str, predicted: str | None, gold: dict) -> bool:
    if predicted is None:
        return False
    if field == "company":
        return squash(predicted) == squash(gold["company"])
    if field == "date":
        p, g = parse_date(predicted), parse_date(gold["date"])
        return p is not None and p == g
    if field == "total":
        # The label is read as typed: one label (receipt 474) is "43.7", which amount() can't read.
        return amount(predicted) is not None and amount(predicted) == typed_amount(gold["total"])
    if field == "location":
        address = " " + normalise(re.sub(r"[^\w\s]", " ", gold["address"])) + " "
        places = [normalise(p) for p in predicted.split(",")]
        return any(f" {p} " in address for p in places)
    raise ValueError(field)


# ---- main --------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ocr", choices=["gold", "easyocr", "tesseract"], default="gold")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev",
                        help="dev = first 70%% (used to develop the rules), test = held-out last 30%%")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--merchants", action="store_true",
                        help="correct company names against the known-merchant list")
    args = parser.parse_args()

    ids = sorted(p.stem for p in (SROIE / "key").glob("*.json"))
    cut = round(len(ids) * 0.7)
    ids = {"dev": ids[:cut], "test": ids[cut:], "all": ids}[args.split][: args.limit]
    args.ocr_label = args.ocr  # keep output names per text source and split
    args.ocr = (f"{args.ocr}_{args.split}" + (f"_{args.limit}" if args.limit else "")
                + ("_merchants" if args.merchants else ""))
    merchants, leave_own_out = None, False
    if args.merchants:
        if args.split == "test":
            merchants = MerchantList.load()
        else:  # dev / all: dev labels, each receipt's own label left out while it is scored
            sys.path.insert(0, str(ROOT / "scripts"))
            from build_merchants import dev_company_labels

            merchants, leave_own_out = MerchantList(dev_company_labels()), True
        print(f"Known-merchant list: {len(merchants)} merchants")
    corrected = {v: 0 for v in VARIANTS}  # company names replaced by a known merchant
    get_text = gold_text if args.ocr_label == "gold" else (lambda rid: ocr_text(rid, args.ocr_label))
    ocr_seconds = 0.0

    counts = {v: {f: {"labelled": 0, "predicted": 0, "correct": 0} for f in FIELDS} for v in VARIANTS}
    near = {v: 0 for v in VARIANTS}  # company names correct apart from OCR slips
    errors = {v: [] for v in VARIANTS}
    seconds = {v: 0.0 for v in VARIANTS}
    started = time.time()
    for n, rid in enumerate(ids, 1):
        gold = json.loads((SROIE / "key" / f"{rid}.json").read_text(encoding="utf-8", errors="replace"))
        t0 = time.perf_counter()
        text = get_text(rid)
        ocr_seconds += time.perf_counter() - t0
        own = gold.get("company", "").strip() if leave_own_out else ""
        if own:
            merchants.remove(own)
        for variant, switches in VARIANTS.items():
            t0 = time.perf_counter()
            fields = receipt_fields(text, extract_entities(text, **switches), merchants)
            seconds[variant] += time.perf_counter() - t0
            corrected[variant] += fields["company_as_read"] is not None
            for f in FIELDS:
                expected = gold.get("address" if f == "location" else f, "").strip()
                if not expected:  # 2 of 626 labels are missing a field: skip, don't score
                    continue
                ok = is_correct(f, fields[f], gold)
                counts[variant][f]["labelled"] += 1
                counts[variant][f]["predicted"] += fields[f] is not None
                counts[variant][f]["correct"] += ok
                if f == "company":
                    near[variant] += is_near(fields[f], expected)
                if not ok:
                    row = [rid, f, expected, fields[f] or ""]
                    if args.merchants:  # what was read before the known-merchant correction
                        row.append(fields["company_as_read"] or "" if f == "company" else "")
                    errors[variant].append(row)
        if own:
            merchants.add(own)
        if n % 50 == 0:
            print(f"  {n}/{len(ids)} receipts ({time.time() - started:.0f}s)", flush=True)

    RESULTS.mkdir(exist_ok=True)
    metrics = {}
    lines = [f"# SROIE evaluation — {args.ocr} text, {len(ids)} receipts\n",
             "| Variant | Field | Precision | Recall | F1 |", "|---|---|---|---|---|"]
    for variant in VARIANTS:
        metrics[variant] = {}
        for f in FIELDS:
            c = counts[variant][f]
            p = c["correct"] / c["predicted"] if c["predicted"] else 0.0
            r = c["correct"] / c["labelled"] if c["labelled"] else 0.0
            f1 = 2 * p * r / (p + r) if p + r else 0.0
            metrics[variant][f] = {"precision": p, "recall": r, "f1": f1, **c}
            lines.append(f"| {variant} | {f} | {p:.3f} | {r:.3f} | {f1:.3f} |")
        macro = sum(metrics[variant][f]["f1"] for f in FIELDS) / len(FIELDS)
        metrics[variant]["macro_f1"] = macro
        metrics[variant]["ms_per_receipt"] = 1000 * seconds[variant] / len(ids)
        metrics[variant]["company_near_match_recall"] = near[variant] / counts[variant]["company"]["labelled"]
        if args.merchants:
            metrics[variant]["company_names_corrected"] = corrected[variant]
        lines.append(f"| **{variant}** | **macro F1** | | | **{macro:.3f}** |")
        with open(RESULTS / f"errors_{args.ocr}_{variant}.csv", "w", newline="", encoding="utf-8") as fh:
            header = ["id", "field", "expected", "predicted"] + (["read_before_correction"] if args.merchants else [])
            csv.writer(fh).writerows([header, *errors[variant]])

    lines.append("\n| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |"
                 "\n|---|---|---|")
    lines += [f"| {v} | {metrics[v]['company_near_match_recall']:.3f} | {metrics[v]['ms_per_receipt']:.1f} |"
              for v in VARIANTS]
    if args.merchants:
        lines.append("\nCompany names replaced by a known merchant: "
                     + ", ".join(f"{v} {corrected[v]}" for v in VARIANTS) + f" (of {len(ids)} receipts).")
    if args.ocr_label != "gold":
        lines.append(f"\nText extraction: {ocr_seconds / len(ids):.1f} s / receipt this run "
                     "(near 0 when the OCR text came from the cache).")
    summary = "\n".join(lines) + "\n"
    (RESULTS / f"summary_{args.ocr}.md").write_text(summary, encoding="utf-8")
    (RESULTS / f"metrics_{args.ocr}.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
