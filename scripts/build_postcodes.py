"""Build data/postcodes.csv, the postcode -> town table used by dms/postcodes.py.

Reads the address labels of the SROIE *dev* split only (the first 70 % of receipts by
id, as in scripts/evaluate.py), so the held-out test receipts never leak into it.
For each postcode the town printed after it is collected ("47400 PJ" -> Petaling Jaya)
and the most common one kept. A rare town spelling that is only a slip of a commoner
one ("SHAN ALAM" beside "SHAH ALAM") is merged into it first.

Usage:  python scripts/build_postcodes.py
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from rapidfuzz import fuzz

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dms.postcodes import DEFAULT_TABLE, canonical_town, find_postcodes, state_of  # noqa: E402

SROIE = ROOT / "data" / "sroie" / "data"
TYPO_SIMILARITY = 85  # town names this close, the rarer one a slip of the commoner


def dev_addresses() -> list[str]:
    ids = sorted(p.stem for p in (SROIE / "key").glob("*.json"))
    out = []
    for rid in ids[: round(len(ids) * 0.7)]:
        key = json.loads((SROIE / "key" / f"{rid}.json").read_text(encoding="utf-8", errors="replace"))
        if key.get("address", "").strip():
            out.append(" ".join(key["address"].split()))
    return out


def main() -> None:
    towns: dict[str, Counter[str]] = defaultdict(Counter)
    for address in dev_addresses():
        for pc in find_postcodes(address):
            if pc.town:
                towns[pc.postcode][canonical_town(pc.town)] += 1

    overall = Counter()
    for counts in towns.values():
        overall.update(counts)
    fix = {}
    for name, n in overall.items():
        better = [o for o, m in overall.items()
                  if m > n and o != name and fuzz.ratio(name.upper(), o.upper()) >= TYPO_SIMILARITY]
        if better:
            fix[name] = max(better, key=lambda o: overall[o])
            print(f"  town typo merged: {name!r} -> {fix[name]!r}")

    rows = []
    for postcode, counts in sorted(towns.items()):
        merged = Counter()
        for name, n in counts.items():
            merged[fix.get(name, name)] += n
        town, n = merged.most_common(1)[0]
        rows.append({"postcode": postcode, "town": town, "state": state_of(postcode), "seen": n})
    with open(DEFAULT_TABLE, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["postcode", "town", "state", "seen"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} postcodes from {len(dev_addresses())} dev addresses -> {DEFAULT_TABLE}")


if __name__ == "__main__":
    main()
