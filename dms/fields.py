"""Pick a receipt's key fields out of its entities.

NER finds *every* organisation, date and amount on a receipt. A receipt has one
merchant, one date and one grand total, so these rules choose among them:

- company:  the merchant found from the layout (role "merchant"), else the first ORG;
            if a known-merchant list is given, a name OCR nearly got right is replaced
            by the known spelling (dms/merchants.py), and the name as read is kept in
            "company_as_read"
- date:     the first DATE (rule-found preferred)
- total:    the largest amount on a "TOTAL" line (not subtotal / tax / cash),
            adjusted by a rounding line; else the subtotal; else the largest amount
- location: the town of each postcode on the receipt (data/postcodes.csv, else the
            town printed after it, dms/postcodes.py) first, then the LOC entities in
            order (rule-found preferred); if there is neither, the postcode's state
"""

from __future__ import annotations

import re

from dms.merchants import MerchantList
from dms.ner import Entity
from dms.postcodes import canonical_town, find_postcodes, state_of, town_of

_TOTAL_LINE = re.compile(r"\btotal\b|\bamount\s*due\b|\bnett?\b|\bgrand\b", re.I)
_NOT_TOTAL = re.compile(
    r"sub\s*-?\s*total|total\s*(?:qty|quantity|items?|disc\w*|saving\w*|(?:gst|sst|tax)\b)|"
    r"\bexcl\w*|\b(?:cash|tender\w*|change|paid|rounding|round\s*adj\w*)\b",
    re.I,
)
_SUBTOTAL_LINE = re.compile(r"sub\s*-?\s*total", re.I)
_ROUNDING_LINE = re.compile(r"\bround(?:ing|\s*adj)", re.I)
_ROUNDED_TOTAL = re.compile(r"\btotal\b[^\n]*\bround|\bround\w*\s+total", re.I)  # "TOTAL AFTER ROUNDING"
_NEGATIVE = re.compile(r"-\s*(?:RM\s*)?\.?\d|\(\s*\d*\.\d{2}\s*\)|\d\.\d{2}\s*-", re.I)  # -0.02 -RM0.02 (0.02) 0.02-
_MAX_ROUNDING = 0.05  # ringgit rounds to the nearest 5 sen
_AMOUNT = re.compile(r"-?\d[\d,]*[.,]\d{2}(?!\d)")


def amount(text: str) -> float | None:
    """'RM 1,234.50' -> 1234.5, '-0.01' -> -0.01, OCR slips '33,92' / '68. 87' -> 33.92 / 68.87"""
    m = _AMOUNT.search(text.replace(" ", ""))
    if not m:
        return None
    digits = m.group()
    whole, cents = digits[:-3].replace(",", "").replace(".", ""), digits[-2:]  # last sep is decimal
    return float(f"{whole or 0}.{cents}")


def typed_amount(value: str) -> float | None:
    """A total as a person types it: '302.10', 'RM 1,302.1', '302' -> a number; anything else -> None."""
    plain = re.sub(r"(?i)rm|,|\s", "", value)
    try:
        return round(float(plain), 2) if plain else None
    except ValueError:
        return amount(value)


def line_of(text: str, ent: Entity) -> str:
    start = text.rfind("\n", 0, ent.start) + 1
    end = text.find("\n", ent.end)
    return text[start: end if end != -1 else len(text)]


def receipt_fields(text: str, entities: list[Entity],
                   merchants: MerchantList | None = None) -> dict[str, str | None]:
    company = _company(entities)
    fix = merchants.correct(company) if merchants is not None else None
    return {
        "company": fix.corrected if fix else company,
        "date": _first(entities, "DATE"),
        "total": _total(text, entities),
        "location": _locations(text, entities),
        "company_as_read": company if fix else None,  # set only when the name was corrected
    }


def _prefer_rules(entities: list[Entity], label: str) -> list[Entity]:
    found = [e for e in entities if e.label == label]
    return [e for e in found if e.source == "rule"] or found


def _first(entities: list[Entity], label: str) -> str | None:
    found = _prefer_rules(entities, label)
    return found[0].text if found else None


def _locations(text: str, entities: list[Entity]) -> str | None:
    # Postcodes are part of the rules layer: not used when only spaCy found the entities.
    postcodes = find_postcodes(text) if any(e.source == "rule" for e in entities) else []
    towns = [town_of(pc.postcode) or canonical_town(pc.town) for pc in postcodes if pc.town or town_of(pc.postcode)]
    places = towns + [e.text for e in _prefer_rules(entities, "LOC")]
    if not places:
        places = [state for state in map(state_of, (pc.postcode for pc in postcodes)) if state]
    unique = {}
    for place in places:  # "Shah Alam" and "SHAH ALAM" once, in the first spelling
        unique.setdefault(place.lower(), place)
    return ", ".join(unique.values()) or None


def _company(entities: list[Entity]) -> str | None:
    merchant = [e for e in entities if e.role == "merchant"]
    return merchant[0].text if merchant else _first(entities, "ORG")


def _total(text: str, entities: list[Entity]) -> str | None:
    money = []  # (amount, line number, line)
    for e in entities:
        value = amount(e.text) if e.label == "MONEY" else None
        if value is not None:
            money.append((value, text.count("\n", 0, e.start), line_of(text, e)))
    if not money:
        return None

    # The receipt already states the rounded amount paid: "TOTAL AFTER ROUNDING 85.10",
    # or "ROUNDING RM 45.35" (an amount too big to be a rounding adjustment).
    rounded = [m for m in money if _ROUNDED_TOTAL.search(m[2])
               or (_ROUNDING_LINE.search(m[2]) and abs(m[0]) > _MAX_ROUNDING)]
    if rounded:
        return f"{max(rounded, key=lambda m: m[0])[0]:.2f}"

    totals =[m for m in money if _TOTAL_LINE.search(m[2]) and not _NOT_TOTAL.search(m[2])]
    subtotals = [m for m in money if _SUBTOTAL_LINE.search(m[2])]
    others = [m for m in money if not _NOT_TOTAL.search(m[2]) and not _ROUNDING_LINE.search(m[2])]
    pool = totals or subtotals or others or money
    best_value, best_line, _ = max(pool, key=lambda m: m[0])

    # "TOTAL 60.31 / ROUNDING ADJ -0.01": the amount paid is the rounded 60.30.
    rounding = [m for m in money if _ROUNDING_LINE.search(m[2]) and 0 < abs(m[0]) <= _MAX_ROUNDING]
    if rounding:
        r_value, r_line, r_text = rounding[0]
        if r_value > 0 and _NEGATIVE.search(r_text):
            r_value = -r_value
        adjusted = round(best_value + r_value, 2)
        if adjusted in {round(v, 2) for v, _, _ in pool} or r_line > best_line:
            best_value = adjusted
    return f"{best_value:.2f}"
