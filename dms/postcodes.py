"""Malaysian postcodes: find the town printed after a postcode, and look postcodes up.

Almost every Malaysian address ends "<5-digit postcode> <town>[, <state>]":
"47400 PETALING JAYA, SELANGOR", "52000 KL", "40170 SHAH ALAM SELANGOR D.E."
The town after the postcode is a place even when it is missing from the place
gazetteer in dms/ner.py ("DENGKIL", "BATANG BERJUNTAI") or abbreviated ("PJ", "KL").

The postcode itself identifies the town, so it also recovers a town that OCR garbled
("40170 SHAN ALAM") or that isn't printed at all:

- data/postcodes.csv: postcode -> town, built from the SROIE *dev* address labels by
  scripts/build_postcodes.py (the most common town printed after each postcode)
- state: from the postcode's first two digits (Pos Malaysia's ranges, STATE_RANGES)
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from rapidfuzz import fuzz

DEFAULT_TABLE = Path(__file__).resolve().parent.parent / "data" / "postcodes.csv"

# First two digits of the postcode -> state / federal territory.
STATE_RANGES = [
    ((1, 2), "Perlis"), ((5, 9), "Kedah"), ((10, 14), "Pulau Pinang"), ((15, 18), "Kelantan"),
    ((20, 24), "Terengganu"), ((25, 28), "Pahang"), ((30, 36), "Perak"), ((39, 39), "Pahang"),
    ((40, 48), "Selangor"), ((49, 49), "Pahang"), ((50, 60), "Kuala Lumpur"), ((62, 62), "Putrajaya"),
    ((63, 68), "Selangor"), ((69, 69), "Pahang"), ((70, 73), "Negeri Sembilan"), ((75, 78), "Melaka"),
    ((79, 86), "Johor"), ((87, 87), "Labuan"), ((88, 91), "Sabah"), ((93, 98), "Sarawak"),
]

# Short forms printed on receipts.
ABBREVIATIONS = {"KL": "Kuala Lumpur", "PJ": "Petaling Jaya", "JB": "Johor Bahru",
                 "KK": "Kota Kinabalu", "SG": "Sungai", "SG.": "Sungai", "BT": "Batu", "BDR": "Bandar"}

_STATES = ("johor|kedah|kelantan|melaka|malacca|negeri sembilan|pahang|pulau pinang|penang|perak|"
           "perlis|sabah|sarawak|selangor|terengganu|wilayah persekutuan|w\\.?\\s?p\\.?|"
           "sel|jhr|n\\.?\\s?s|pg")  # short forms: "SHAH ALAM.SEL"
# Words after the town that are not part of it: a state, the country, "Darul Ehsan" style titles.
_TRAILER = re.compile(rf"(?:[\s,.]+(?:{_STATES}|malaysia|d\.?\s?e\.?|darul\s+\w+))+[\s,.]*$", re.I)
# "47400 PETALING JAYA, SELANGOR": 5 digits not part of a longer number, phone or reg. no.,
# then up to 4 words of letters (the town), stopping at a comma, digit or line end.
_POSTCODE_TOWN = re.compile(
    r"(?<![\w\-/:#.])(\d{5})(?![\d\-/])[ \t,.]*"
    r"([A-Za-z][A-Za-z'.]*(?:[ \t]+[A-Za-z][A-Za-z'.]*){0,4})?")
# "LOT 11995", "P.T. 33198": a land-lot number, not a postcode.
_LOT_BEFORE = re.compile(r"\b(?:lot|p\.?\s?t|no)\.?[\s,]*$", re.I)
# "BATU 4", "SEK U9": a mile marker or section after the number is a street, not a town.
_DIGIT_AFTER = re.compile(r"[ \t]*\w*\d")
# Lines where a 5-digit number is not a postcode.
_NOT_ADDRESS = re.compile(r"\b(?:inv\w*|receipt|bill|doc|order|tel|fax|phone|gst|sst|reg|no\s*:|total|cash)\b", re.I)


@dataclass(frozen=True)
class PostcodeTown:
    postcode: str
    start: int            # postcode's offsets in the text
    end: int
    town: str | None      # the town as printed, e.g. "PETALING JAYA" / "PJ" / None
    town_start: int = -1
    town_end: int = -1


def state_of(postcode: str) -> str | None:
    if not re.fullmatch(r"\d{5}", postcode):
        return None
    prefix = int(postcode[:2])
    return next((state for (lo, hi), state in STATE_RANGES if lo <= prefix <= hi), None)


def find_postcodes(text: str) -> list[PostcodeTown]:
    """Every postcode on an address line, with the town printed after it (if any)."""
    found = []
    for line in re.finditer(r"[^\n]+", text):
        if _NOT_ADDRESS.search(line.group()):
            continue
        for m in _POSTCODE_TOWN.finditer(line.group()):
            if state_of(m.group(1)) is None or _LOT_BEFORE.search(line.group()[:m.start()]):
                continue  # not a Malaysian postcode range, or a lot number
            start, end = line.start() + m.start(1), line.start() + m.end(1)
            town = re.sub(r"(?:\s+\S)+$", "", m.group(2) or "")  # stray OCR letters: "SELANGOR i"
            words = town.split()
            if len(words) > 1 and fuzz.ratio(words[-1].upper().strip(".,"), "MALAYSIA") >= 70:
                town = town[: town.rstrip().rfind(words[-1])].rstrip()  # OCR'd "MALAYSIA": "NATAYSIA"
            trimmed = "" if _TRAILER.fullmatch(" " + town) else _TRAILER.sub("", town).rstrip(" .,'")
            if trimmed and _DIGIT_AFTER.match(line.group(), m.start(2) + len(trimmed)):
                continue  # "33198, BATU 4 JALAN KAPAR", "17920 SEK U9"
            if len(trimmed.replace(".", "")) >= 2:
                town_start = line.start() + m.start(2)
                found.append(PostcodeTown(m.group(1), start, end, trimmed,
                                          town_start, town_start + len(trimmed)))
            elif not trimmed and (town or m.group(1) in load_table()):
                # only a state after it ("43300 SELANGOR"), or a known postcode ending the line
                found.append(PostcodeTown(m.group(1), start, end, None))
    return found


def canonical_town(printed: str) -> str:
    """'PJ' -> 'Petaling Jaya', 'SHAH ALAM.' -> 'Shah Alam', 'SG BESI' -> 'Sungai Besi'"""
    words = printed.strip(" .,").split()
    if len(words) == 1 and words[0].upper() in ABBREVIATIONS:
        return ABBREVIATIONS[words[0].upper()]
    words = [ABBREVIATIONS.get(w.upper(), w) if i == 0 else w for i, w in enumerate(words)]
    return " ".join(w if w[:1].isupper() and not w.isupper() else w.capitalize() for w in words)


@lru_cache(maxsize=4)
def load_table(path: str | Path = DEFAULT_TABLE) -> dict[str, str]:
    """postcode -> town, from the CSV made by scripts/build_postcodes.py ({} if missing)."""
    path = Path(path)
    if not path.exists():
        return {}
    with open(path, encoding="utf-8", newline="") as fh:
        return {row["postcode"]: row["town"] for row in csv.DictReader(fh)}


def town_of(postcode: str, table: dict[str, str] | None = None) -> str | None:
    return (load_table() if table is None else table).get(postcode)
