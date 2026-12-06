"""Tests for turning SROIE labels into BIO training data (no trained model needed)."""

from dms.bert_ner import (BASE_MODEL, LABEL_ID, bio_tags, encode_windows, find_total,
                          find_value, label_spans)

RECEIPT = """MUTIARA HARDWARE &
ELECTRICAL SDN BHD
NO.53, JALAN SS21/1,
47400 PETALING JAYA
DATE: 25/12/2018
SUBTOTAL        8.50
TOTAL           9.00
CASH           10.00
CHANGE          1.00"""

GOLD = {"company": "MUTIARA HARDWARE & ELECTRICAL SDN BHD", "date": "25/12/2018",
        "address": "NO.53, JALAN SS21/1, 47400 PETALING JAYA", "total": "9.00"}


def test_values_are_found_across_line_breaks_and_spacing():
    start, end = find_value(RECEIPT, "mutiara hardware & electrical sdn bhd")
    assert RECEIPT[start:end] == "MUTIARA HARDWARE &\nELECTRICAL SDN BHD"
    start, end = find_value(RECEIPT, "NO. 53,JALAN SS21/1, 47400 PETALING JAYA")
    assert RECEIPT[start:end].endswith("PETALING JAYA")


def test_fuzzy_match_only_when_asked():
    assert find_value(RECEIPT, "MUTIARA HARDWARE & ELECTRICAL SDN BND") is None  # OCR slip
    assert find_value(RECEIPT, "MUTIARA HARDWARE & ELECTRICAL SDN BND", fuzzy_cutoff=90) is not None


def test_total_prefers_the_total_line():
    receipt = "TOTAL 9.00\nCASH 9.00"
    assert find_total(receipt, "9.00") == (6, 10)
    assert find_total("CASH 9.00\nPAID 9.00", "9.00") == (15, 19)  # no TOTAL line: the last one


def test_bio_tags():
    tagged = dict(bio_tags(RECEIPT, label_spans(RECEIPT, GOLD)))
    assert tagged["MUTIARA"] == "B-COMPANY"
    assert tagged["ELECTRICAL"] == "I-COMPANY"
    assert tagged["25/12/2018"] == "B-DATE"
    assert tagged["9.00"] == "B-TOTAL"
    assert tagged["10.00"] == "O"
    assert tagged["NO.53,"] == "B-ADDRESS" and tagged["PETALING"] == "I-ADDRESS"


def test_long_receipts_are_split_into_windows_with_labels_on_first_tokens():
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(BASE_MODEL)
    words = ["MUTIARA"] * 300
    tags = ["B-COMPANY"] + ["I-COMPANY"] * 299
    windows = encode_windows(tokenizer, words, tags, max_length=64, stride=16)
    assert len(windows) > 1
    for w in windows:
        assert len(w["input_ids"]) <= 64
        for i, (wid, label) in enumerate(zip(w["word_ids"], w["labels"])):
            first_token = wid is not None and (i == 0 or w["word_ids"][i - 1] != wid)
            assert (label != -100) == first_token
            if first_token:
                assert label == LABEL_ID[tags[wid]]
