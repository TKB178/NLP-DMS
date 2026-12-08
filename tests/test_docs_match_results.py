"""The scores quoted in README.md and the report must match results/metrics_*.json.

The scores are typed into the docs by hand, so a re-run of scripts/evaluate.py (e.g. a
scoring fix) leaves stale copies behind. When this test fails, update the doc, not the test:
the message names the README table cell, or the report score, that no longer matches.
"""
import json
import re
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
README = ROOT / "README.md"
REPORT = ROOT / "docs" / "BMDS2123 NLP 202609 - Report.docx"


def metric(run, *keys):
    """A score from results/metrics_<run>.json, e.g. metric("gold_test", "rules", "macro_f1")."""
    value = json.loads((RESULTS / f"metrics_{run}.json").read_text(encoding="utf-8"))
    for key in keys:
        value = value[key]
    return value


def f1(run, variant, field):
    return metric(run, variant, field, "f1")


def macro3(run, variant):
    """Macro F1 over company, date and total, the three fields every model predicts."""
    return sum(f1(run, variant, f) for f in ("company", "date", "total")) / 3


# ---------------------------------------------------------------- README tables

def _sections(text):
    """{heading: body} for every markdown heading."""
    parts = re.split(r"^#{2,4} (.+)$", text, flags=re.M)
    return {parts[i].strip(): parts[i + 1] for i in range(1, len(parts) - 1, 2)}


def _tables(body):
    """Each markdown table in body as a list of rows, each row a list of cleaned cells."""
    tables, current = [], []
    for line in body.splitlines():
        line = line.strip()
        if line.startswith("|"):
            cells = [c.strip().replace("**", "").replace("\\*", "") for c in line.strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                current.append(cells)
        elif current:
            tables.append(current)
            current = []
    if current:
        tables.append(current)
    return tables


SECTIONS = _sections(README.read_text(encoding="utf-8"))


def readme_cell(section, row, column):
    """The cell at (row, column) of the table in `section` whose header has `column`.

    For "before → after" cells, the "after" value.
    """
    for table in _tables(SECTIONS[section]):
        header = table[0]
        if column in header:
            for cells in table[1:]:
                if cells[0] == row:
                    return cells[header.index(column)].split("→")[-1].strip()
            raise KeyError(f"no row {row!r} in the {section!r} table with column {column!r}")
    raise KeyError(f"no table with column {column!r} under README heading {section!r}")


FIELDS = ["Company", "Date", "Total", "Location"]

README_CLAIMS = []  # (section, row, column, expected value)


def claim(section, row, column, value):
    README_CLAIMS.append((section, row, column, value))


# Results (F1): held-out test, dataset text, 188 receipts.
for column, variant in [("Rules", "rules"), ("spaCy only", "model"), ("Hybrid", "hybrid")]:
    for field in FIELDS:
        claim("Results (F1)", field, column, f1("gold_test", variant, field.lower()))
    claim("Results (F1)", "Macro F1", column, metric("gold_test", variant, "macro_f1"))

# Last row of the dev-split development history.
_LAST_DEV_ROW = "+ postcode → town (see [Postcode → town](#postcode--town))"
for field in FIELDS:
    claim("Results (F1)", _LAST_DEV_ROW, field, f1("gold_dev", "rules", field.lower()))
claim("Results (F1)", _LAST_DEV_ROW, "Macro F1", metric("gold_dev", "rules", "macro_f1"))

# End to end: OCR engine comparison (rules).
for column, run in [("Dataset OCR text", "gold_test_40"), ("EasyOCR", "easyocr_test_40"),
                    ("Tesseract", "tesseract_test_40"), ("Tesseract, all 188", "tesseract_test")]:
    section = "End to end: OCR engine comparison"
    for field in FIELDS:
        claim(section, field, column, f1(run, "rules", field.lower()))
    claim(section, "Macro F1", column, metric(run, "rules", "macro_f1"))
    claim(section, "Company near-match recall", column,
          metric(run, "rules", "company_near_match_recall"))

# Fine-tuned DistilBERT vs rules.
for column, run, variant in [
    ("Rules (dataset text)", "distilbert_gold_test", "rules"),
    ("DistilBERT (dataset text)", "distilbert_gold_test", "distilbert"),
    ("Rules (Tesseract)", "distilbert_tesseract_test", "rules"),
    ("DistilBERT (Tesseract)", "distilbert_tesseract_test", "distilbert"),
]:
    section = "Fine-tuned DistilBERT vs rules"
    for field in FIELDS[:3]:
        claim(section, field, column, f1(run, variant, field.lower()))
    claim(section, "Macro F1 (company, date, total)", column,
          metric(run, variant, "macro_f1_company_date_total"))
    claim(section, "Company near-match recall", column,
          metric(run, variant, "company_near_match_recall"))
    if variant == "distilbert":
        claim(section, "Full address (≥ 90 % similar)", column, f1(run, variant, "address"))

# Postcode → town: the "after" side of each cell.
for row, run in [("Dataset text, 188", "gold_test"), ("Tesseract, 188", "tesseract_test"),
                 ("EasyOCR, first 40", "easyocr_test_40")]:
    section = "Postcode → town"
    claim(section, row, "Precision", metric(run, "rules", "location", "precision"))
    claim(section, row, "Recall", metric(run, "rules", "location", "recall"))
    claim(section, row, "F1 before → after", f1(run, "rules", "location"))
    claim(section, row, "Macro F1 before → after", metric(run, "rules", "macro_f1"))

# Merchant-name correction, held-out test: the "after" side.
for row, run in [("Tesseract, 188 receipts", "tesseract_test_merchants"),
                 ("EasyOCR, first 40", "easyocr_test_40_merchants"),
                 ("Dataset text, 188", "gold_test_merchants")]:
    section = "Merchant-name correction"
    claim(section, row, "Company F1 before → after", f1(run, "rules", "company"))
    claim(section, row, "Macro F1 before → after", metric(run, "rules", "macro_f1"))

# All four NER models compared.
for row, gold, tess in [
    ("Rules", macro3("gold_test", "rules"), macro3("tesseract_test", "rules")),
    ("Hybrid (rules + spaCy)", macro3("gold_test", "hybrid"), macro3("tesseract_test", "hybrid")),
    ("DistilBERT (fine-tuned)",
     metric("distilbert_gold_test", "distilbert", "macro_f1_company_date_total"),
     metric("distilbert_tesseract_test", "distilbert", "macro_f1_company_date_total")),
    ("spaCy only", macro3("gold_test", "model"), macro3("tesseract_test", "model")),
]:
    section = "All four NER models compared"
    claim(section, row, "Macro F1, dataset text", gold)
    claim(section, row, "Macro F1, Tesseract text", tess)
_FOUR_MODEL_FIELDS = {"Rules": ("gold_test", "rules"), "Hybrid (rules + spaCy)": ("gold_test", "hybrid"),
                      "DistilBERT (fine-tuned)": ("distilbert_gold_test", "distilbert"),
                      "spaCy only": ("gold_test", "model")}
for row, (run, variant) in _FOUR_MODEL_FIELDS.items():
    for field in FIELDS[:3]:
        claim("All four NER models compared", row, field, f1(run, variant, field.lower()))


@pytest.mark.parametrize("section,row,column,expected", README_CLAIMS,
                         ids=[f"{s} | {r} | {c}" for s, r, c, _ in README_CLAIMS])
def test_readme_score_matches_results(section, row, column, expected):
    assert readme_cell(section, row, column) == f"{expected:.3f}", (
        f"README.md '{section}' table, row {row!r}, column {column!r} is stale: "
        f"results/ now gives {expected:.3f}"
    )


# ---------------------------------------------------------------- Report

# The headline scores the report must quote. A re-run that moves one of them makes the
# new value missing from the report, so the test fails until the report is updated.
REPORT_CLAIMS = {
    "rules F1, company (dataset text, test)": f1("gold_test", "rules", "company"),
    "rules F1, date (dataset text, test)": f1("gold_test", "rules", "date"),
    "rules F1, total (dataset text, test)": f1("gold_test", "rules", "total"),
    "rules F1, location (dataset text, test)": f1("gold_test", "rules", "location"),
    "rules macro F1 (dataset text, test)": metric("gold_test", "rules", "macro_f1"),
    "spaCy-only macro F1 (dataset text, test)": metric("gold_test", "model", "macro_f1"),
    "rules macro F1, Tesseract, all 188": metric("tesseract_test", "rules", "macro_f1"),
    "rules macro F1, EasyOCR, first 40": metric("easyocr_test_40", "rules", "macro_f1"),
    "rules macro F1, Tesseract, first 40": metric("tesseract_test_40", "rules", "macro_f1"),
    "rules macro F1 (c/d/t), dataset text": metric("distilbert_gold_test", "rules",
                                                   "macro_f1_company_date_total"),
    "DistilBERT macro F1 (c/d/t), dataset text": metric("distilbert_gold_test", "distilbert",
                                                        "macro_f1_company_date_total"),
    "rules macro F1 with merchant correction, Tesseract": metric(
        "tesseract_test_merchants", "rules", "macro_f1"),
    "rules company F1 with merchant correction, Tesseract": f1(
        "tesseract_test_merchants", "rules", "company"),
}


def _report_text():
    xml = zipfile.ZipFile(REPORT).read("word/document.xml").decode("utf-8")
    return re.sub(r"<[^>]+>", "", xml.replace("</w:p>", "\n"))


@pytest.mark.parametrize("name,expected", REPORT_CLAIMS.items(), ids=list(REPORT_CLAIMS))
def test_report_quotes_current_score(name, expected):
    assert f"{expected:.3f}" in _report_text(), (
        f"{REPORT.name} never quotes {expected:.3f}, the current {name}: "
        f"update the report (and re-export the PDF)"
    )
