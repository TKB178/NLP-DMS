"""Correcting OCR'd merchant names against the known-merchant list (dms/merchants.py)."""

from dms.fields import receipt_fields
from dms.merchants import MerchantList, squash
from dms.ner import extract_entities

KNOWN = MerchantList([
    "GARDENIA BAKERIES (KL) SDN BHD",
    "COSWAY (M) SDN BHD",
    "AEON CO. (M) BHD",
    "MR. D.I.Y. (M) SDN BHD",
])


def test_squash_ignores_case_spacing_and_punctuation():
    assert squash("Gardenia Bakeries (KL) Sdn. Bhd.") == "GARDENIABAKERIESKLSDNBHD"


def test_an_ocr_slip_is_corrected_to_the_known_spelling():
    fix = KNOWN.correct("GARDENIA BAKERIES (KL) SDN BND")
    assert fix.corrected == "GARDENIA BAKERIES (KL) SDN BHD"
    assert fix.original == "GARDENIA BAKERIES (KL) SDN BND"
    assert fix.score >= 90


def test_a_known_name_in_another_spelling_needs_no_correction():
    assert KNOWN.correct("Gardenia Bakeries (KL) Sdn. Bhd.") is None


def test_an_unknown_merchant_is_left_alone():
    assert KNOWN.correct("KOPI SENJA TRADING") is None
    assert KNOWN.correct("ECOSWAY.COM SDN BHD") is None  # 90 % like COSWAY, but more than slips apart
    assert KNOWN.correct(None) is None


def test_an_equally_close_pair_is_not_guessed():
    twins = MerchantList(["ABCD TRADING SDN BHD", "ABCE TRADING SDN BHD"])
    assert twins.correct("ABCX TRADING SDN BHD") is None


def test_remove_undoes_one_add():
    known = MerchantList(["MUTIARA MART SDN BHD", "MUTIARA MART SDN BHD"])
    known.remove("MUTIARA MART SDN BHD")
    assert "MUTIARA MART SDN BHD" in known
    known.remove("MUTIARA MART SDN BHD")
    assert "MUTIARA MART SDN BHD" not in known and len(known) == 0


def test_load_skips_comments_and_a_missing_file_gives_an_empty_list(tmp_path):
    path = tmp_path / "merchants.txt"
    path.write_text("# header\nMUTIARA MART SDN BHD\n\nKOPI SENJA TRADING\n", encoding="utf-8")
    assert MerchantList.load(path).names() == ["KOPI SENJA TRADING", "MUTIARA MART SDN BHD"]
    assert len(MerchantList.load(tmp_path / "missing.txt")) == 0


def test_receipt_fields_uses_the_known_spelling_and_keeps_what_was_read():
    text = "GARDENIA BAKERIES (KL) SDN BND\n(139386-X)\nLOT 3, JALAN PELABUR 23/1\n40300 SHAH ALAM\nTOTAL 12.40\n"
    entities = extract_entities(text, use_model=False)
    plain = receipt_fields(text, entities)
    assert plain["company"] == "GARDENIA BAKERIES (KL) SDN BND" and plain["company_as_read"] is None
    fixed = receipt_fields(text, entities, KNOWN)
    assert fixed["company"] == "GARDENIA BAKERIES (KL) SDN BHD"
    assert fixed["company_as_read"] == "GARDENIA BAKERIES (KL) SDN BND"
    assert fixed["total"] == plain["total"] == "12.40"
