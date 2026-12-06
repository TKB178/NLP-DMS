"""End-to-end tests for NER and the three-step search.

Uses plain-text receipts so OCR isn't needed. The spaCy and sentence-transformer
models are real, so the first run downloads them.
"""

from pathlib import Path

import pytest

from dms.extract import ocr_image, tesseract_cmd
from dms.fields import receipt_fields
from dms.highlight import highlight_html
from dms.ner import Entity, extract_entities, guess_label
from dms.pipeline import DMS
from dms.similar import Embedder

KL_RECEIPT = """MUTIARA MART SDN BHD
(1234567-K)
LOT 12, JALAN TUN RAZAK
50400 KUALA LUMPUR
TEL: 03-2145 6789
SST ID: W10-1808-32000123
Invoice No: INV-2026-00121
Date: 03/11/2026  Time: 14:32
WHITE BREAD 400G            2       8.40
TOTAL                       RM 39.80
"""

IPOH_RECEIPT = """KOPI SENJA TRADING (PG0765432-T)
23 JALAN SULTAN YUSSUF
30000 IPOH, PERAK
Receipt No: KS-2026-3381
Date: 10 Nov 2026
TOTAL 16.60
"""


def by_label(entities):
    out = {}
    for e in entities:
        out.setdefault(e.label, []).append(e.text)
    return out


def test_rules_find_receipt_entities():
    found = by_label(extract_entities(KL_RECEIPT, use_model=False))
    assert found["ORG"] == ["MUTIARA MART SDN BHD"]
    assert "KUALA LUMPUR" in found["LOC"]
    assert "03/11/2026" in found["DATE"]
    assert "RM 39.80" in found["MONEY"]
    assert found["INVOICE_NO"] == ["INV-2026-00121"]
    assert set(found["REG_NO"]) == {"1234567-K", "W10-1808-32000123"}
    assert found["PHONE"] == ["03-2145 6789"]


def test_org_line_drops_trailing_registration_number():
    found = by_label(extract_entities(IPOH_RECEIPT, use_model=False))
    assert found["ORG"] == ["KOPI SENJA TRADING"]
    assert "10 Nov 2026" in found["DATE"]
    assert "16.60" in found["MONEY"]
    assert {"IPOH", "PERAK"} <= set(found["LOC"])


def test_east_malaysian_phone_and_bill_to_person():
    text = "TEL: 088-234 567\nBill To: Nurul Aisyah binti Ahmad\n"
    found = by_label(extract_entities(text))
    assert found["PHONE"] == ["088-234 567"]
    assert found["PERSON"] == ["Nurul Aisyah binti Ahmad"]


def test_model_noise_is_filtered():
    text = "LOT 12, JALAN TUN RAZAK\n30000 IPOH\nTEL: 05-241 9090\nWHITE COFFEE    2    9.00\nSUBTOTAL 9.00\n"
    found = by_label(extract_entities(text))
    assert found.get("ORG", []) == []
    assert "30000" not in found.get("DATE", [])


def merchant(text):
    return receipt_fields(text, extract_entities(text, use_model=False))["company"]


@pytest.mark.parametrize("header, expected", [
    # name split over two lines is rejoined
    ("POPULAR BOOK\nCO. (M) SDN BHD\n(CO. NO. 113825-W)\nNO 8, JALAN 7/118B", "POPULAR BOOK\nCO. (M) SDN BHD"),
    # three-line name with a bracket across lines
    ("AIK HUAT HARDWARE\nENTERPRISE (SETIA\nALAM) SDN BHD\n822737-X\nNO. 17-G, JALAN SETIA",
     "AIK HUAT HARDWARE\nENTERPRISE (SETIA\nALAM) SDN BHD"),
    # legal name preferred over the trading name above it
    ("KIKU JAPANESE RESTAURANT\nTK DIVISION KITCHEN SDN BHD\n1202152-P\n19-1, JALAN MALINJA 2",
     "TK DIVISION KITCHEN SDN BHD"),
    # name and registration number on one line; the floor line is part of the address
    ("AEON CO. (M) BHD (126926-H)\n3RD FLR, AEON TAMAN MALURI SC\nJLN JEJAKA", "AEON CO. (M) BHD"),
    # no company-type word: the line just above the address
    ("TAN WOON YANN\nINDAH GIFT & HOME DECO\n27,JALAN DEDAP 13,\n81100 JOHOR BAHRU", "INDAH GIFT & HOME DECO"),
    # OCR slip in the suffix, registration number and branch code trimmed
    ("KING'S CONFECTIONERY S/B 273500-U (KSB)\nNO 2, JALAN MAJU", "KING'S CONFECTIONERY S/B"),
    ("#000002 BAIFU (M) SDN BND\n(123456-A)\nLOT 5", "BAIFU (M) SDN BND"),
])
def test_merchant_from_layout(header, expected):
    assert merchant(header + "\nTOTAL 9.00\n") == expected


@pytest.mark.parametrize("lines, expected", [
    ("TOTAL INCLUDES GST 6% 9.00\nCASH 50.00\nCHANGE 41.00", "9.00"),          # "6%" isn't an amount
    ("TOTAL SALES (INCLUSIVE GST) RM 2.50\nCASH RM 5.00", "2.50"),              # GST in a total line
    ("TOTAL AMT RM 60.31\nROUNDING ADJ -0.01\nCASH RM 70.30", "60.30"),         # apply rounding
    ("TOTAL RM 33.92\nROUNDING ADJUSTMENT -RM 0.02\nTOTAL ROUNDED RM 33.90", "33.90"),
    ("TOTAL SALES RM 45.34\nROUNDING RM 45.35\nCREDIT RM 45.35", "45.35"),      # "ROUNDING" = rounded total
    ("SUBTOTAL: 28.60\nCASH 100.00\nCHANGE 71.40", "28.60"),                     # no total line
])
def test_total_selection(lines, expected):
    text = "SHOP SDN BHD\n(123456-A)\n" + lines + "\n"
    assert receipt_fields(text, extract_entities(text, use_model=False))["total"] == expected


def test_entity_offsets_point_at_the_text():
    for e in extract_entities(KL_RECEIPT):
        assert KL_RECEIPT[e.start:e.end] == e.text


def test_guess_label_recognises_a_place():
    assert guess_label("Johor Bahru") == "LOC"


@pytest.fixture(scope="module")
def embedder():
    return Embedder()


@pytest.fixture
def dms(tmp_path, embedder):
    system = DMS(tmp_path / "test.sqlite3", embedder=embedder)
    system.ingest(tmp_path / "kl.txt", text=KL_RECEIPT)
    system.ingest(tmp_path / "ipoh.txt", text=IPOH_RECEIPT)
    return system


def test_exact_search_returns_the_document_with_the_entity_highlighted(dms):
    result = dms.search("Kuala Lumpur")
    assert result.match_type == "exact"
    assert [h.filename for h in result.hits] == ["kl.txt"]
    assert [e.text for e in result.hits[0].matched] == ["KUALA LUMPUR"]


def test_misspelt_query_falls_back_to_fuzzy(dms):
    result = dms.search("Kuala Lumpr")
    assert result.match_type == "fuzzy"
    assert [h.filename for h in result.hits] == ["kl.txt"]


def test_missing_place_falls_back_to_similar_places(dms):
    result = dms.search("Johor Bahru")
    assert result.match_type == "similar"
    assert result.hits
    assert all(label == "LOC" for _, label, _ in result.terms)


# Real towns the embedding model barely knows score under SIMILAR_MIN_SCORE against every
# place in these receipts ("alor setar" -> "perak" 0.26, "port dickson" -> "kuala lumpur"
# 0.24), but a query recognised as a place still gets the closest place, never nothing.
@pytest.mark.parametrize("query", ["Alor Setar", "Port Dickson"])
def test_a_recognised_place_with_only_weak_matches_still_gets_the_closest_place(dms, query):
    result = dms.search(query)
    assert result.match_type == "similar"
    assert [label for _, label, _ in result.terms] == ["LOC"]
    assert result.hits and all(h.matched for h in result.hits)


# Both score just over 0.3 against these receipts ("banana" -> "perak" 0.33,
# "weather today" -> "16.60" 0.32), so a too-low bar would return them.
@pytest.mark.parametrize("query", ["banana", "weather today"])
def test_a_nonsense_query_finds_nothing_rather_than_an_unrelated_entity(dms, query):
    result = dms.search(query)
    assert result.match_type == "none"
    assert not result.hits


def test_label_filter(dms):
    assert dms.search("Kuala Lumpur", label="ORG").match_type != "exact"


def test_reingesting_a_file_replaces_it(dms, tmp_path):
    dms.ingest(tmp_path / "kl.txt", text=KL_RECEIPT)
    assert len(dms.store.documents()) == 2


def test_field_corrections_are_saved_and_blank_ones_dropped(dms):
    doc_id = dms.store.documents()[0]["id"]
    dms.store.set_field_edits(doc_id, {"total": " 42.20 ", "date": "  "})
    assert dms.store.field_edits(doc_id) == {"total": "42.20"}
    dms.store.set_field_edits(doc_id, {})
    assert dms.store.field_edits(doc_id) == {}


def test_field_corrections_survive_rerunning_ner(dms):
    doc = dms.store.documents()[0]
    dms.store.set_field_edits(doc["id"], {"company": "KL MART"})
    dms.rerun_ner()
    new = next(d for d in dms.store.documents() if d["filename"] == doc["filename"])
    assert dms.store.field_edits(new["id"]) == {"company": "KL MART"}


def test_a_failed_ner_rerun_keeps_the_documents_and_their_corrections(dms, monkeypatch):
    doc = dms.store.documents()[0]
    dms.store.set_field_edits(doc["id"], {"company": "KL MART"})

    def broken_ner(*args, **kwargs):
        raise OSError("spaCy model en_core_web_sm is not installed")

    monkeypatch.setattr("dms.pipeline.extract_entities", broken_ner)
    with pytest.raises(OSError):
        dms.rerun_ner()
    assert len(dms.store.documents()) == 2
    assert dms.store.field_edits(doc["id"]) == {"company": "KL MART"}
    assert dms.search("Kuala Lumpur").match_type == "exact"


def test_a_merchant_the_user_corrects_becomes_a_known_merchant(dms):
    assert "KL MART SDN BHD" not in dms.merchant_list()
    dms.store.set_field_edits(dms.store.documents()[0]["id"], {"company": "KL MART SDN BHD"})
    known = dms.merchant_list()
    assert "KL MART SDN BHD" in known
    assert known.correct("KL MART SDN BND").corrected == "KL MART SDN BHD"


def test_clear_removes_every_document_and_search_finds_nothing(dms):
    dms.store.set_field_edits(dms.store.documents()[0]["id"], {"total": "1.00"})
    assert dms.store.clear() == 2
    assert dms.store.documents() == []
    assert dms.store.conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0] == 0
    assert dms.store.conn.execute("SELECT COUNT(*) FROM field_edits").fetchone()[0] == 0
    assert dms.search("Kuala Lumpur").match_type == "none"


def test_deleting_a_document_deletes_its_corrections(dms):
    doc_id = dms.store.documents()[0]["id"]
    dms.store.set_field_edits(doc_id, {"total": "1.00"})
    dms.store.delete_document(doc_id)
    assert dms.store.field_edits(doc_id) == {}


@pytest.mark.skipif(not tesseract_cmd(), reason="Tesseract not installed")
def test_tesseract_reads_a_sample_receipt():
    sample = Path(__file__).resolve().parent.parent / "data" / "samples" / "r01_mutiara_mart.png"
    if not sample.exists():
        pytest.skip("run scripts/make_samples.py first")
    text = ocr_image(str(sample), engine="tesseract")
    entities = extract_entities(text, use_model=False)
    fields = receipt_fields(text, entities)
    assert fields["company"] == "MUTIARA MART SDN BHD"
    assert fields["total"] == "42.19"
    # The sample font's zeros must read as "0", not "@" (Consolas did: "@3-2145 6789").
    assert "@" not in text
    found = {(e.label, e.text) for e in entities}
    assert ("PHONE", "03-2145 6789") in found
    assert ("REG_NO", "1234567-K") in found


def test_highlight_escapes_html():
    text = "<b>ACME SDN BHD</b>"
    html = highlight_html(text, [Entity("ACME SDN BHD", "ORG", 3, 15)])
    assert "&lt;b&gt;" in html and "<mark" in html


# ---- fine-tuned DistilBERT ----------------------------------------------------

def test_weak_labels_find_sroie_answers_in_the_text():
    from dms.bert_ner import bio_tags, label_spans

    text = "BOOK TA .K(TAMAN DAYA) SDN BND\nNO.53 JALAN SAGU 18\n25/12/2018\nITEM 9.00\nTOTAL: 9.00"
    gold = {"company": "BOOK TA .K (TAMAN DAYA) SDN BHD", "date": "25/12/2018", "total": "9.00"}
    tags = bio_tags(text, label_spans(text, gold))
    assert [(w, t) for w, t in tags if t != "O"] == [  # the company is matched despite the OCR slip "BND"
        ("BOOK", "B-COMPANY"), ("TA", "I-COMPANY"), (".K(TAMAN", "I-COMPANY"),
        ("DAYA)", "I-COMPANY"), ("SDN", "I-COMPANY"), ("BND", "I-COMPANY"),
        ("25/12/2018", "B-DATE"), ("9.00", "B-TOTAL"),
    ]
    assert tags[-1] == ("9.00", "B-TOTAL")  # the amount on the TOTAL line, not the item price


@pytest.mark.skipif(not (Path(__file__).resolve().parent.parent / "models" / "distilbert-sroie"
                         / "config.json").exists(),
                    reason="run scripts/finetune_distilbert.py first")
def test_fine_tuned_distilbert_reads_a_receipt():
    from dms.bert_ner import load

    fields = load().fields(KL_RECEIPT)
    assert fields["date"] == "03/11/2026"
    assert fields["total"] is not None and "39.80" in fields["total"]
