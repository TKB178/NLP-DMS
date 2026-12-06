"""Compare Tesseract settings on SROIE development receipts.

Reproduces the experiment behind TESSERACT_CONFIG in dms/extract.py: which page-
segmentation mode (PSM) and which image preprocessing give the best end-to-end
result. Only *dev* receipts are used, so the held-out test split stays untouched.

For each setting and receipt:  image -> preprocessing -> Tesseract -> NER (rules)
-> key fields, compared with the labels exactly as in scripts/evaluate.py.

  mean field accuracy = average over receipts of (fields correct / fields labelled)

Settings compared (all use the LSTM engine, --oem 1):
  psm6           page = one uniform block of text   (the current default)
  psm4           page = one column of text of variable sizes
  psm6_enlarge   psm6, scans whose longer side is under 1500 px doubled in size
  psm6_otsu      psm6, Otsu binarisation (one black/white threshold for the image)
  psm6_adaptive  psm6, adaptive binarisation (a threshold per 31x31 neighbourhood)

Usage:
  python scripts/tune_tesseract.py                 # first 100 dev receipts
  python scripts/tune_tesseract.py --limit 30 --settings psm6 psm4
Writes results/tesseract_tuning.md and results/tesseract_tuning.json.
OCR text is cached in data/sroie_cache/tune/<setting>/, so re-runs are instant.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dms.extract import TESSERACT_MAX_SIDE, _prepare, tesseract_cmd  # noqa: E402
from dms.fields import receipt_fields  # noqa: E402
from dms.ner import extract_entities  # noqa: E402
from evaluate import FIELDS, SROIE, is_correct  # noqa: E402  (scripts/evaluate.py)

CACHE = ROOT / "data" / "sroie_cache" / "tune"
RESULTS = ROOT / "results"
ENLARGE_BELOW = 1500  # px, longer side


def _gray(image: np.ndarray) -> np.ndarray:
    import cv2

    return cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)


def enlarge(image: np.ndarray) -> np.ndarray:
    import cv2

    if max(image.shape[:2]) >= ENLARGE_BELOW:
        return image
    return cv2.resize(image, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)


def otsu(image: np.ndarray) -> np.ndarray:
    import cv2

    return cv2.threshold(_gray(image), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def adaptive(image: np.ndarray) -> np.ndarray:
    import cv2

    return cv2.adaptiveThreshold(_gray(image), 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                 cv2.THRESH_BINARY, 31, 15)


# setting -> (page-segmentation mode, preprocessing applied after dms.extract._prepare)
SETTINGS = {
    "psm6": (6, None),
    "psm4": (4, None),
    "psm6_enlarge": (6, enlarge),
    "psm6_otsu": (6, otsu),
    "psm6_adaptive": (6, adaptive),
}


def ocr(receipt_id: str, setting: str) -> str:
    """Same steps as dms.extract._tesseract, with this setting's PSM and preprocessing."""
    cached = CACHE / setting / f"{receipt_id}.txt"
    if cached.exists():
        return cached.read_text(encoding="utf-8")
    import pytesseract

    pytesseract.pytesseract.tesseract_cmd = tesseract_cmd()
    psm, preprocess = SETTINGS[setting]
    image = _prepare(str(SROIE / "img" / f"{receipt_id}.jpg"), TESSERACT_MAX_SIDE)
    if preprocess:
        image = preprocess(image)
    raw = pytesseract.image_to_string(image, config=f"--oem 1 --psm {psm}")
    text = "\n".join(line.strip() for line in raw.splitlines() if line.strip())
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text(text, encoding="utf-8")
    return text


def score(receipt_id: str, text: str) -> dict[str, bool]:
    """Which labelled fields the rules pipeline gets right on this text."""
    gold = json.loads((SROIE / "key" / f"{receipt_id}.json").read_text(encoding="utf-8", errors="replace"))
    fields = receipt_fields(text, extract_entities(text, use_model=False))
    return {f: is_correct(f, fields[f], gold) for f in FIELDS
            if gold.get("address" if f == "location" else f, "").strip()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=100, help="first N dev receipts (default 100)")
    parser.add_argument("--settings", nargs="+", choices=list(SETTINGS), default=list(SETTINGS))
    args = parser.parse_args()
    if not tesseract_cmd():
        sys.exit("Tesseract is not installed: winget install UB-Mannheim.TesseractOCR")

    ids = sorted(p.stem for p in (SROIE / "key").glob("*.json"))
    ids = ids[: round(len(ids) * 0.7)][: args.limit]  # dev split only, as in evaluate.py

    metrics = {}
    for setting in args.settings:
        started = time.time()
        per_receipt, field_hits = [], {f: [0, 0] for f in FIELDS}  # correct, labelled
        for n, rid in enumerate(ids, 1):
            result = score(rid, ocr(rid, setting))
            per_receipt.append(sum(result.values()) / len(result))
            for f, ok in result.items():
                field_hits[f][0] += ok
                field_hits[f][1] += 1
            if n % 25 == 0:
                print(f"  {setting}: {n}/{len(ids)} ({time.time() - started:.0f}s)", flush=True)
        metrics[setting] = {
            "mean_field_accuracy": sum(per_receipt) / len(per_receipt),
            **{f: c / t for f, (c, t) in field_hits.items()},
        }
        print(f"{setting}: mean field accuracy {metrics[setting]['mean_field_accuracy']:.3f}", flush=True)

    best = max(metrics, key=lambda s: metrics[s]["mean_field_accuracy"])
    lines = [f"# Tesseract settings - first {len(ids)} SROIE dev receipts\n",
             "Rules NER; accuracy per field and mean field accuracy (higher is better).\n",
             "| Setting | Company | Date | Total | Location | **Mean field accuracy** |",
             "|---|---|---|---|---|---|"]
    for s in sorted(metrics, key=lambda s: -metrics[s]["mean_field_accuracy"]):
        m = metrics[s]
        mark = " (best)" if s == best else ""
        lines.append(f"| {s}{mark} | {m['company']:.3f} | {m['date']:.3f} | {m['total']:.3f} | "
                     f"{m['location']:.3f} | **{m['mean_field_accuracy']:.3f}** |")
    summary = "\n".join(lines) + "\n"
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "tesseract_tuning.md").write_text(summary, encoding="utf-8")
    (RESULTS / "tesseract_tuning.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print("\n" + summary)


if __name__ == "__main__":
    main()
