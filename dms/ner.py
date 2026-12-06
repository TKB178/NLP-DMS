"""Named Entity Recognition for receipts and invoices.

Two layers work together:

1. Rules (regular expressions + a gazetteer of Malaysian places + the town after
   a postcode, dms/postcodes.py) for
   receipt-specific entities that a general-purpose model does not know:
   invoice numbers, company registration / SST numbers, ringgit amounts,
   Malaysian phone numbers and merchant names ending in "SDN BHD" etc.
2. spaCy's statistical model (en_core_web_sm) for general entities such as
   people, organisations, places and dates.

When both layers tag overlapping text, the rule wins, because the rules are
written for this document type and are more precise on it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Iterator

from dms.postcodes import find_postcodes

LABELS = {
    "ORG": "Merchant / organisation",
    "LOC": "Location (city, state, area)",
    "DATE": "Date",
    "MONEY": "Amount of money",
    "INVOICE_NO": "Invoice / receipt number",
    "REG_NO": "Company / SST registration number",
    "PHONE": "Phone number",
    "PERSON": "Person",
}


@dataclass(frozen=True)
class Entity:
    text: str
    label: str
    start: int  # character offsets into the document text
    end: int
    source: str = "rule"  # "rule" or "model"
    role: str = ""        # "merchant" for the receipt's own company (not stored in the DB)

    @property
    def norm(self) -> str:
        return normalise(self.text)


def normalise(text: str) -> str:
    """Lower-case, collapse whitespace and trim edge punctuation, for matching."""
    return " ".join(text.lower().split()).strip(" .,:;-")


# --------------------------------------------------------------------------
# Layer 1: rules
# --------------------------------------------------------------------------

MALAYSIAN_PLACES = [
    # States and federal territories
    "Johor", "Kedah", "Kelantan", "Melaka", "Malacca", "Negeri Sembilan",
    "Pahang", "Penang", "Pulau Pinang", "Perak", "Perlis", "Sabah", "Sarawak",
    "Selangor", "Terengganu", "Kuala Lumpur", "Wilayah Persekutuan",
    "Putrajaya", "Labuan",
    # Cities, towns and well-known areas
    "Johor Bahru", "Iskandar Puteri", "Skudai", "Kulai", "Batu Pahat", "Muar",
    "Kluang", "Petaling Jaya", "Shah Alam", "Subang Jaya", "Klang", "Puchong",
    "Cheras", "Ampang", "Kajang", "Bangi", "Cyberjaya", "Rawang", "Sepang",
    "Seri Kembangan", "Setapak", "Wangsa Maju", "Kepong", "Bangsar",
    "Mont Kiara", "Bukit Bintang", "George Town", "Butterworth",
    "Bayan Lepas", "Ipoh", "Taiping", "Teluk Intan", "Seremban", "Nilai",
    "Port Dickson", "Kuantan", "Temerloh", "Bentong", "Kuala Terengganu",
    "Kota Bharu", "Alor Setar", "Sungai Petani", "Kangar", "Kota Kinabalu",
    "Sandakan", "Tawau", "Kuching", "Miri", "Sibu", "Bintulu",
]

_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"


def _place_pattern(places: list[str]) -> re.Pattern:
    # Longest names first so "Johor Bahru" wins over "Johor".
    alternatives = [
        r"\s+".join(re.escape(word) for word in place.split())
        for place in sorted(places, key=len, reverse=True)
    ]
    return re.compile(r"\b(" + "|".join(alternatives) + r")\b", re.I)


# (label, compiled regex, capture group holding the entity)
_PATTERNS: list[tuple[str, re.Pattern, int]] = [
    ("LOC", _place_pattern(MALAYSIAN_PLACES), 1),
    ("INVOICE_NO", re.compile(
        r"\b(?:invoice|inv|receipt|bill|doc|order)\s*(?:no|num|number|#)\.?\s*[:#]?\s*"
        r"([A-Z0-9][A-Z0-9\-/]{2,})", re.I), 1),
    ("REG_NO", re.compile(
        r"\b(?:co\.?\s*reg\.?\s*no|company\s*no|roc\s*no|reg\.?\s*no|"
        r"sst\s*(?:id|no|reg(?:istration)?\s*no)|gst\s*(?:id|no|reg(?:istration)?\s*no))"
        r"\.?\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]{4,})", re.I), 1),
    # e.g. "(1234567-K)" for companies, "(PG0765432-T)" for sole proprietors
    ("REG_NO", re.compile(r"\(([A-Z]{0,3}\d{5,7}-[A-Z])\)"), 1),
    ("DATE", re.compile(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.](?:\d{4}|\d{2}))\b"), 1),
    ("DATE", re.compile(rf"\b(\d{{1,2}}[\s\-]{_MONTHS}[\s\-,]*\d{{2,4}})\b", re.I), 1),
    ("PHONE", re.compile(r"(?<![\d-])((?:\+?60|0)\d{1,2}[\s\-]?\d{3,4}[\s\-]?\d{3,4})(?!\d)"), 1),
    # The customer named on an invoice, e.g. "Bill To: Nurul Aisyah binti Ahmad"
    ("PERSON", re.compile(
        r"\b(?:bill\s*to|sold\s*to|customer|attn|name)\s*:\s*([A-Za-z][A-Za-z'@. ]+?)\s*$",
        re.I | re.M), 1),
    ("MONEY", re.compile(r"\b(RM\s?\d{1,3}(?:,\d{3})*(?:(?:\.\s?|,)\d{2})?)(?![\d,])", re.I), 1),
]

# Lines about money: every amount on them is a MONEY entity ("TOTAL INCL GST 6% 9.00").
_MONEY_LINE = re.compile(
    r"\b(?:total|sub\s*-?\s*total|amount|amt|cash|change|round\w*|balance|nett?|due|paid|tender\w*)\b",
    re.I,
)
# "12.50", "1,234.50", and OCR-garbled decimals "33,92" / "68. 87"
_AMOUNT = re.compile(r"(?<![\d.,])-?\d{1,3}(?:,\d{3})*(?:\.\s?|,)\d{2}(?![\d%,])")


def _money_lines(text: str) -> Iterator[Entity]:
    for line in re.finditer(r"[^\n]+", text):
        if _MONEY_LINE.search(line.group()):
            for m in _AMOUNT.finditer(line.group()):
                start, end = line.start() + m.start(), line.start() + m.end()
                yield Entity(text[start:end], "MONEY", start, end, "rule")


# ---- organisations ---------------------------------------------------------

# Company-type words. OCR often misreads "SDN BHD" as "SDN BND" or "SDN.BHD".
_LEGAL_SUFFIX = re.compile(r"\b(?:sdn\.?\s*b[hn]d\.?|s\s*/\s*b|berhad|bhd\.?|plt)(?=\W|$)", re.I)
_ORG_KEYWORD = re.compile(
    r"\b(?:sdn\.?\s*b[hn]d|s\s*/\s*b|berhad|enterprise|trading|restoran|restaurant|farmasi|"
    r"pharmacy|perniagaan|syarikat)\b",
    re.I,
)
_NOT_ORG = re.compile(r"\b(?:thank|total|invoice|receipt|cash|change)\b", re.I)
_TRAILING_REG = re.compile(r"\s*\(?\s*[A-Z]{0,3}\d{4,}[\w\-]*\s*\)?\s*$", re.I)  # "(1234567-K)"
_LEADING_OWNER = re.compile(r"(?:dimiliki\s*(?:oleh)?|owned\s*by)\s*:?\s*", re.I)  # used with .match
_LEADING_JUNK = re.compile(r"[#*]\S*\s+")  # "#000002 BAIFU (M) SDN BHD"


def _org_lines(text: str) -> Iterator[Entity]:
    """Any line containing "SDN BHD", "ENTERPRISE", "RESTORAN"... names an organisation."""
    for line in re.finditer(r"[^\n]+", text):
        if _ORG_KEYWORD.search(line.group()) and not _NOT_ORG.search(line.group()):
            span = _clean_name_span(text, line.start(), line.end())
            if span:
                yield Entity(text[span[0]:span[1]], "ORG", span[0], span[1], "rule")


def _clean_name_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Trim spaces, "DIMILIKI:" / "#000002" prefixes and a registration number with what follows."""
    value = text[start:end]
    start += len(value) - len(value.lstrip())
    prefix = _LEADING_OWNER.match(text, start) or _LEADING_JUNK.match(text, start)
    if prefix:
        start = prefix.end()
    value = text[start:end]
    reg = _REG_NUMBER.search(value)  # "KING'S CONFECTIONERY S/B 273500-U (KSB)"
    if reg and len(re.findall(r"[A-Za-z]{2,}", value[:reg.start()])) >= 2:
        value = value[:reg.start()]
    trimmed = _TRAILING_REG.sub("", value).rstrip(" \t(,-:")
    end = start + len(trimmed)
    return (start, end) if end - start >= 3 else None


# A registration number ("789417-W", "JM0325955-V"), an address or a phone line
# marks the end of the merchant's name block at the top of a receipt.
_REG_NUMBER = re.compile(r"\b[A-Z]{0,3}\d{5,12}\s*-?\s*[A-Z]\b", re.I)  # 789417-W, 1074617K
_REG_LABEL = re.compile(  # "conpany": a common OCR slip
    r"\b(?:(?:co[mn]pany|co)\.?\s*(?:reg\.?)?\s*no|reg\.?\s*no|br\.?\s*no|roc|brn|gst|sst|tel|fax|h/p)\b",
    re.I)
# A short line that is only a registration number, even with OCR slips: "PBS 7-W", "JMO32B956-V"
_REG_ONLY_LINE = re.compile(r"^\W*[A-Z0-9][A-Z0-9 .]{2,14}-\s*[A-Z0-9]\W*$", re.I)
_ADDRESS_START = re.compile(r"^\s*(?:no\.?\s*\d|\d+[A-Z]?\s*,)", re.I)  # "NO. 53", "109, SS21"
_ADDRESS_WORD = re.compile(
    r"\b(?:jalan|jln|jl|lorong|lrg|taman|tmn|persiaran|lebuh|flr|floor|level|blk|block|lot|"
    r"wisma|plaza|menara|kompleks|tower|seksyen|bandar)\b", re.I)
_POSTCODE_TOWN = re.compile(r"\b\d{5}\b.*[A-Za-z]{3}")
_NOT_NAME = re.compile(r"\b(?:tax\s*invoice|invoice|receipt|cash\s*bill|welcome|tel|fax|e-?mail|www)\b|@|\.com", re.I)
_GENERIC_WORDS = {"CO", "M", "THE", "OF", "AND"}


def _is_anchor(line: str) -> bool:
    """A registration-number, address or contact line: the end of the name block."""
    if _LEGAL_SUFFIX.search(line):  # "99 SPEED MART S/B", "AEON CO. (M) BHD (126926-H)"
        return False
    if _REG_LABEL.search(line) or _REG_ONLY_LINE.match(line):  # "GST ID:", "TEL", "PBS 7-W"
        return True
    reg = _REG_NUMBER.search(line)  # a bare "(872981-V)", not "KEDAI ABC (123456-X)"
    if reg and len(re.findall(r"[A-Za-z]{2,}", line[:reg.start()])) < 2:
        return True
    if _ADDRESS_START.match(line) or _POSTCODE_TOWN.search(line):
        return True
    return bool(_ADDRESS_WORD.search(line) and re.search(r"\d", line))  # "3RD FLR", "K3-113,JL"


_STREET_WORD = re.compile(r"\b(?:jalan|jln|jl|lorong|lrg|persiaran|lebuh|taman|tmn)\b", re.I)


def _is_name_like(line: str) -> bool:
    letters = sum(c.isalpha() for c in line)
    digits = sum(c.isdigit() for c in line)
    return (letters >= 3 and letters >= digits and not _is_anchor(line)
            and not _NOT_NAME.search(line) and not _STREET_WORD.search(line))


def _needs_previous_line(name: str) -> bool:
    """Is this only the end of a name, e.g. "CO. (M) SDN BHD", "SDN BHD" or "ALAM) SDN BHD"?"""
    s = name.strip()
    if re.match(r"(?:&|and\b|\(|\)|co\b|sdn|bhd|s\s*/\s*b|berhad|enterprise|trading)", s, re.I):
        return True
    if s.count(")") > s.count("("):
        return True
    core = re.sub(r"\([^)]*\)", " ", _LEGAL_SUFFIX.sub(" ", s))
    words = [w for w in re.findall(r"[A-Za-z']+", core) if w.upper() not in _GENERIC_WORDS]
    return not words  # tried "< 2 words": joined "SARANG HAE YO" onto "TRENDYMAX (M) SDN BHD"


def find_merchant(text: str) -> tuple[int, int] | None:
    """Character span of the receipt's own company name, found from the layout.

    The merchant is the block of name-like lines just above the first registration
    number / address / phone line. Within that block the legal name (with SDN BHD
    etc.) is preferred over a trading name, and a name split over lines is rejoined.
    """
    lines = [(m.start(), m.end(), m.group()) for m in re.finditer(r"[^\n]+", text)][:15]
    anchor = next((i for i, (_, _, line) in enumerate(lines) if i > 0 and _is_anchor(line)), None)
    if anchor is None:
        return None
    block, i = [], anchor - 1
    while i >= 0 and len(block) < 4 and _is_name_like(lines[i][2]):
        block.insert(0, i)
        i -= 1
    if not block:
        return None
    legal = [j for j in block if _LEGAL_SUFFIX.search(lines[j][2])]
    if not legal:
        # OCR noise can hide the real anchor, so the block lands on later lines;
        # a legal name ("... SDN BHD") among the top lines is then the better bet.
        top_legal = [j for j in range(min(4, len(lines))) if _LEGAL_SUFFIX.search(lines[j][2])
                     and not _NOT_ORG.search(lines[j][2])]
        if top_legal and top_legal[0] < block[0]:
            block, legal = [top_legal[0]], [top_legal[0]]
    last = legal[0] if legal else block[-1]  # tried block[0] (top line): F1 0.780 vs 0.787 on dev
    first = last
    while first > block[0] and (
            _needs_previous_line(" ".join(lines[k][2] for k in range(first, last + 1)))
            or re.search(r"(?:&|\band)\s*$", lines[first - 1][2], re.I)):  # "HARDWARE &" / "ELECTRICAL"
        first -= 1
    return _clean_name_span(text, lines[first][0], lines[last][1])


def _merchant(text: str) -> Iterator[Entity]:
    span = find_merchant(text)
    if span:
        yield Entity(text[span[0]:span[1]], "ORG", span[0], span[1], "rule", role="merchant")


def _rule_entities(text: str) -> Iterator[Entity]:
    yield from _merchant(text)  # first, so it wins a tie with a keyword line
    yield from _org_lines(text)
    yield from _money_lines(text)
    for label, pattern, group in _PATTERNS:
        for m in pattern.finditer(text):
            start, end = m.span(group)
            yield Entity(text[start:end], label, start, end, "rule")
    # The town printed after a postcode is a place, even one the gazetteer lacks ("43800 DENGKIL")
    for pc in find_postcodes(text):
        if pc.town:
            yield Entity(text[pc.town_start:pc.town_end], "LOC", pc.town_start, pc.town_end, "rule")


# --------------------------------------------------------------------------
# Layer 2: spaCy statistical model
# --------------------------------------------------------------------------

_MODEL_LABELS = {
    "ORG": "ORG", "PERSON": "PERSON", "GPE": "LOC", "LOC": "LOC",
    "FAC": "LOC", "DATE": "DATE", "MONEY": "MONEY",
}


# Words printed on every receipt that a general model mistakes for names.
_RECEIPT_WORDS = {
    "tel", "fax", "jalan", "jln", "lot", "no", "subtotal", "sub", "total", "time", "date",
    "qty", "item", "items", "amount", "amt", "cash", "change", "rounding", "sst", "gst",
    "tax", "invoice", "receipt", "bill", "price", "disc", "discount", "balance", "rm",
}
# A line ending in a price/quantity is a purchased item. OCR often garbles the price
# ("9.00" -> "9 00", "9,00" or just "00"), so any trailing number counts.
_ITEM_LINE = re.compile(r"(?:^|\s)\d+(?:[.,\s]\d{2})?\s*$")
_DATE_LIKE = re.compile(rf"{_MONTHS}|\b(?:19|20)\d{{2}}\b|/", re.I)


@lru_cache(maxsize=1)
def _nlp():
    import spacy

    return spacy.load("en_core_web_sm", disable=["parser", "lemmatizer"])


def _is_noise(value: str, label: str, line: str) -> bool:
    if label in {"ORG", "PERSON", "LOC"}:
        words = re.findall(r"[a-z]+", value.lower())
        if not words or all(w in _RECEIPT_WORDS or len(w) < 2 for w in words):
            return True
        if _ITEM_LINE.search(line):  # product names are not organisations or people
            return True
    if label == "DATE" and not _DATE_LIKE.search(value):  # "30000", "49 00"
        return True
    return False


def _model_entities(text: str) -> Iterator[Entity]:
    for ent in _nlp()(text).ents:
        label = _MODEL_LABELS.get(ent.label_)
        value = ent.text.strip()
        # Receipts are line-based: an entity spanning two lines is almost always noise.
        if not label or "\n" in value or len(value) < 2:
            continue
        start = ent.start_char + (len(ent.text) - len(ent.text.lstrip()))
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", start)
        line = text[line_start: line_end if line_end != -1 else len(text)]
        if _is_noise(value, label, line):
            continue
        yield Entity(value, label, start, start + len(value), "model")


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------

def _resolve_overlaps(candidates: list[Entity]) -> list[Entity]:
    """Keep non-overlapping entities: rules before model, then longer spans first."""
    ranked = sorted(candidates, key=lambda e: (e.source != "rule", -(e.end - e.start), e.start))
    kept: list[Entity] = []
    for ent in ranked:
        if all(ent.end <= k.start or ent.start >= k.end for k in kept):
            kept.append(ent)
    return sorted(kept, key=lambda e: e.start)


def extract_entities(text: str, use_model: bool = True, use_rules: bool = True) -> list[Entity]:
    """Find all entities in a document's text, ordered by position.

    use_rules / use_model switch each layer off, to compare them in the evaluation.
    """
    candidates = list(_rule_entities(text)) if use_rules else []
    if use_model:
        candidates.extend(_model_entities(text))
    return _resolve_overlaps(candidates)


def guess_label(query: str, use_model: bool = True) -> str | None:
    """Guess what kind of entity a search query is, e.g. "Johor Bahru" -> "LOC"."""
    entities = extract_entities(query, use_model=use_model)
    if not entities:
        return None
    best = max(entities, key=lambda e: e.end - e.start)
    return best.label if (best.end - best.start) >= 0.6 * len(query.strip()) else None
