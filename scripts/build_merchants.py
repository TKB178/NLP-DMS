"""Build data/merchants.txt, the known-merchant list used to correct OCR'd names.

Takes the company labels of the SROIE *dev* split only (the first 70 % of receipts
by id, the same split as scripts/evaluate.py), so the held-out test receipts never
leak into the list. Each merchant is written once, in its most common spelling, and
rare spellings that are only a typo of a common one are dropped.

Usage:  python scripts/build_merchants.py
"""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dms.merchants import DEFAULT_LIST, squash  # noqa: E402

SROIE = ROOT / "data" / "sroie" / "data"
TYPO_SIMILARITY = 94  # a rarer spelling this close to a commoner one is a label typo


def dev_company_labels() -> list[str]:
    ids = sorted(p.stem for p in (SROIE / "key").glob("*.json"))
    dev = ids[: round(len(ids) * 0.7)]
    labels = []
    for rid in dev:
        key = json.loads((SROIE / "key" / f"{rid}.json").read_text(encoding="utf-8", errors="replace"))
        if key.get("company", "").strip():
            labels.append(" ".join(key["company"].split()))
    return labels


def merge_label_typos(counts: Counter[str]) -> dict[str, str]:
    """Map a rare spelling onto a more common one that differs by a slip or two.

    Some labels carry the receipt's own OCR errors: 'GARDENIA BAKERIES (KI ) SDN BHD'
    once beside 45 x '(KL)'. Kept, they would "correct" good names into typos.
    Returns squashed name -> the squashed name it is merged into.
    """
    from rapidfuzz import fuzz

    merged = {}
    for key, n in counts.items():
        better = [k for k, m in counts.items()
                  if m > n and k not in merged and fuzz.ratio(key, k) >= TYPO_SIMILARITY]
        if better:
            merged[key] = max(better, key=lambda k: (counts[k], fuzz.ratio(key, k)))
    return merged


def main() -> None:
    labels = dev_company_labels()
    spellings: dict[str, Counter[str]] = defaultdict(Counter)
    for name in labels:
        spellings[squash(name)][name] += 1
    merged = merge_label_typos(Counter({k: sum(c.values()) for k, c in spellings.items()}))
    for typo, into in sorted(merged.items()):
        print(f"  label typo merged: {spellings[typo].most_common(1)[0][0]!r} -> "
              f"{spellings[into].most_common(1)[0][0]!r}")
    names = sorted(c.most_common(1)[0][0] for k, c in spellings.items() if k not in merged)
    header = ("# Known merchants, one per line: SROIE dev-split company labels\n"
              "# (made by scripts/build_merchants.py; test-split receipts are not included)\n")
    DEFAULT_LIST.write_text(header + "\n".join(names) + "\n", encoding="utf-8")
    print(f"{len(names)} merchants from {len(labels)} dev receipts -> {DEFAULT_LIST}")


if __name__ == "__main__":
    main()
