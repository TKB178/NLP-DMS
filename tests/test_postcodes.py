"""Postcodes: the town after a postcode, the postcode table and the state ranges."""

import pytest

from dms.fields import receipt_fields
from dms.ner import extract_entities
from dms.postcodes import canonical_town, find_postcodes, load_table, state_of, town_of


def towns(text):
    return [(p.postcode, p.town) for p in find_postcodes(text)]


@pytest.mark.parametrize("line, expected", [
    ("75, JALAN SS 22/19, DAMANSARA JAYA, 47400 PJ", [("47400", "PJ")]),
    ("40170 SHAH ALAM SELANGOR D.E.", [("40170", "SHAH ALAM")]),             # state dropped
    ("176 JLN SUNGEI BESI 57100 KUALA LUMPUR.", [("57100", "KUALA LUMPUR")]),
    ("81300 SKUDAI, JOHOR", [("81300", "SKUDAI")]),
    ("40000 SHAH ALAM.SEL", [("40000", "SHAH ALAM")]),                       # short state form
    ("JLN TMN SUBANG JASA 3, 40150 SELANGOR i", [("40150", None)]),          # stray OCR letter
    ("43800 DENGKIL", [("43800", "DENGKIL")]),
    ("Pahang, 69000 Pahang Nataysia", [("69000", None)]),                    # OCR'd "MALAYSIA"
])
def test_town_after_postcode(line, expected):
    assert towns(line) == expected


@pytest.mark.parametrize("line", [
    "LOT P.T. 33198, BATU 4 JALAN KAPAR",  # land-lot number
    "PT17920 SEK U9, SHAH ALAM",
    "TEL: 03-5544 1234",
    "INVOICE NO 12345 ABC",
    "TOTAL 12345 ITEMS",
    "(123456-X)",
])
def test_numbers_that_are_not_postcodes(line):
    assert towns(line) == []


def test_lot_number_and_postcode_on_one_line():
    line = "LOT P.T. 33198, BATU 4 JALAN KAPAR, MUKIM KAPAR 42100 KLANG, SELANGOR"
    assert towns(line) == [("42100", "KLANG")]


def test_town_offsets_point_at_the_text():
    text = "NO 2 JALAN X\n47400 PETALING JAYA, SELANGOR\n"
    (pc,) = find_postcodes(text)
    assert text[pc.start:pc.end] == "47400"
    assert text[pc.town_start:pc.town_end] == "PETALING JAYA"


def test_canonical_town_expands_short_forms():
    assert canonical_town("PJ") == "Petaling Jaya"
    assert canonical_town("KL.") == "Kuala Lumpur"
    assert canonical_town("SG BESI") == "Sungai Besi"
    assert canonical_town("SHAH ALAM") == "Shah Alam"


def test_state_from_the_first_two_digits():
    assert state_of("47400") == "Selangor"
    assert state_of("50450") == "Kuala Lumpur"
    assert state_of("81300") == "Johor"
    assert state_of("93350") == "Sarawak"
    assert state_of("99999") is None
    assert state_of("4740") is None


def test_table_built_from_dev_labels():
    table = load_table()
    assert len(table) > 50
    assert town_of("40300") == "Shah Alam"
    assert town_of("47400") == "Petaling Jaya"


def test_postcode_town_is_a_loc_entity_even_outside_the_gazetteer():
    text = "KEDAI ABC SDN BHD\nNO 2 JALAN X\n43800 DENGKIL\nTOTAL 9.90\n"
    locs = [e.text for e in extract_entities(text, use_model=False) if e.label == "LOC"]
    assert locs == ["DENGKIL"]


def test_location_uses_the_table_to_repair_a_garbled_town():
    text = "KEDAI ABC SDN BHD\nNO 2 JALAN X\n40170 SHAN ALAM SELANGOR\nTOTAL 9.90\n"
    location = receipt_fields(text, extract_entities(text, use_model=False))["location"]
    assert location.split(", ")[0] == "Shah Alam"


def test_location_falls_back_to_the_state():
    # 70450 is not in the dev table and no town is printed, so only the state is known
    assert town_of("70450") is None
    text = "KEDAI ABC SDN BHD\nNO 2 JALAN X, 70450 N.S\nTOTAL 9.90\n"
    assert receipt_fields(text, extract_entities(text, use_model=False))["location"] == "Negeri Sembilan"


def test_an_unknown_postcode_alone_at_a_line_end_is_not_trusted():
    assert towns("NO 2 JALAN X, 70450") == []


def test_spacy_only_entities_do_not_use_postcodes():
    text = "NO 2 JALAN X\n43800 DENGKIL\n"
    assert receipt_fields(text, [])["location"] is None
