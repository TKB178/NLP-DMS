"""Correct OCR-garbled merchant names against a list of known merchants.

OCR usually reads a merchant name *almost* right ("GARDENIA BAKERIES (KL) SDN BND"):
one wrong character fails an exact match. If the name read is very close to a
merchant the system already knows, the known spelling is used instead.

Known merchants come from data/merchants.txt (built from the SROIE *dev* labels by
scripts/build_merchants.py; never from the test split) plus merchant names the user
typed in as corrections in the app.

Names are compared with spacing, punctuation and case removed, by RapidFuzz edit
similarity (0-100). A name is replaced only when the best known name scores at least
THRESHOLD, and no other known merchant fits equally well (then it can't tell which
was meant). THRESHOLD was chosen on the dev split: lower values fix more Tesseract
names but start swapping real merchants with similar names ("COSWAY (M) SDN BHD" /
"ECOSWAY.COM SDN BHD" score 90).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz, process

DEFAULT_LIST = Path(__file__).resolve().parent.parent / "data" / "merchants.txt"
THRESHOLD = 90  # chosen on the dev split: see README, "Merchant-name correction"


def squash(name: str | None) -> str:
    """'Gardenia Bakeries (KL) Sdn. Bhd.' -> 'GARDENIABAKERIESKLSDNBHD'"""
    return re.sub(r"[^A-Z0-9]", "", (name or "").upper())


@dataclass
class Correction:
    original: str
    corrected: str
    score: float  # 0-100 similarity of the squashed names


class MerchantList:
    def __init__(self, names: Iterable[str] = ()):
        self._count: Counter[str] = Counter()  # squashed name -> how many times it was added
        self._display: dict[str, str] = {}     # squashed name -> spelling to show
        for name in names:
            self.add(name)

    @classmethod
    def load(cls, path: str | Path = DEFAULT_LIST) -> MerchantList:
        path = Path(path)
        if not path.exists():
            return cls()
        lines = path.read_text(encoding="utf-8").splitlines()
        return cls(line.strip() for line in lines if line.strip() and not line.startswith("#"))

    def __len__(self) -> int:
        return len(self._count)

    def names(self) -> list[str]:
        return sorted(self._display.values())

    def __contains__(self, name: str) -> bool:
        return squash(name) in self._count

    def add(self, name: str) -> None:
        key = squash(name)
        if len(key) >= 3:
            self._count[key] += 1
            self._display.setdefault(key, " ".join(name.split()))

    def remove(self, name: str) -> None:
        """Undo one add() (the evaluation uses this to leave a receipt's own label out)."""
        key = squash(name)
        if self._count[key] <= 1:
            self._count.pop(key, None)
            self._display.pop(key, None)
        else:
            self._count[key] -= 1

    def correct(self, name: str | None, threshold: float = THRESHOLD) -> Correction | None:
        """The known merchant `name` was probably meant to be, or None to keep it as read.

        Also None when `name` already is a known merchant (nothing to correct).
        """
        key = squash(name)
        if not key or not self._count or key in self._count:
            return None
        best = process.extract(key, list(self._count), scorer=fuzz.ratio, limit=2)
        top_key, top_score, _ = best[0]
        if top_score < threshold:
            return None
        if len(best) > 1 and best[1][1] == top_score:
            return None  # two known merchants fit equally well: don't guess
        return Correction(name, self._display[top_key], top_score)
