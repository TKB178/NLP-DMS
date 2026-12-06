"""Streamlit UI for the receipt & invoice DMS.

Run:  .venv\\Scripts\\python -m streamlit run app.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from dms.bert_ner import MODEL_DIR as BERT_DIR
from dms.extract import IMAGE_EXTS, SUPPORTED_EXTS, ocr_engine, tesseract_cmd
from dms.fields import amount, receipt_fields
from dms.highlight import COLOURS, MATCH_STYLE, highlight_html
from dms.ner import LABELS
from dms.pipeline import DMS

ROOT = Path(__file__).resolve().parent
UPLOADS = ROOT / "data" / "uploads"
SAMPLES = ROOT / "data" / "samples"
RESULTS = ROOT / "results"

NER_MODE_NAMES = {"hybrid": "Hybrid (rules + spaCy)", "rules": "Rules only", "model": "spaCy model only"}
OCR_NAMES = {"tesseract": "Tesseract", "easyocr": "EasyOCR"}
MATCH_SCORE_HELP = {
    "exact": "Exact: the entity equals or contains the query (score 1.00).",
    "fuzzy": "Fuzzy: edit-distance similarity of the spelling (RapidFuzz ratio, 0–1). "
             "Catches typos and OCR mistakes.",
    "similar": "Similar: cosine similarity of sentence embeddings (all-MiniLM-L6-v2), "
               "compared only with entities of the same type.",
}
KEY_FIELDS = [("Merchant", "company"), ("Date", "date"), ("Total (RM)", "total"), ("Location", "location")]

st.set_page_config(page_title="Receipt DMS", page_icon="🧾", layout="wide")


@st.cache_resource
def get_dms() -> DMS:
    return DMS()


@st.cache_data(show_spinner="Running DistilBERT…")
def bert_fields(text: str) -> dict[str, str | None]:
    from dms import bert_ner

    return bert_ner.load().fields(text)


def csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8-sig")  # BOM so Excel reads it as UTF-8


def one_line(value: str | None) -> str:
    return (value or "—").replace("\n", " ")


def key_fields(doc_id: int, text: str, entities) -> tuple[dict[str, str | None], set[str]]:
    """The receipt's key fields with the user's corrections applied, and which fields were corrected."""
    fields = receipt_fields(text, entities, merchants)
    edits = dms.store.field_edits(doc_id)
    fields.update(edits)
    if "company" in edits:
        fields["company_as_read"] = None  # the user's name wins over the known-merchant match
    return fields, set(edits)


@st.cache_data(show_spinner=False)
def pdf_first_page(path: str, modified: float) -> tuple[bytes, int]:
    """PNG of a PDF's first page, and its page count. `modified` makes a changed file re-render."""
    import pymupdf

    with pymupdf.open(path) as pdf:
        return pdf[0].get_pixmap(dpi=110).tobytes("png"), len(pdf)


dms = get_dms()


# Buttons that change state use on_click callbacks, never st.rerun(). A callback runs
# before the page is drawn, so the page shows the new state at once. st.rerun() stops the
# script part-way, and Streamlit then forgets the value of every widget not yet drawn in
# that run: the search box kept showing "Kuala Lumpur" while the results disappeared.
def set_state(name: str, value) -> None:
    st.session_state[name] = value


def drop_state(*names: str) -> None:
    for name in names:
        st.session_state.pop(name, None)


def clear_all_documents() -> None:
    st.session_state["cleared"] = dms.store.clear()
    drop_state("confirm_clear", "confirm_delete", "just_added")


def delete_document(doc_id: int, filename: str) -> None:
    dms.store.delete_document(doc_id)
    drop_state("confirm_delete")
    st.session_state["deleted"] = filename


# ---- sidebar: adding documents and settings --------------------------------
with st.sidebar:
    st.header("Add documents")
    files = st.file_uploader(
        "Receipts or invoices (PDF, image, text)",
        type=sorted(e.lstrip(".") for e in SUPPORTED_EXTS),
        accept_multiple_files=True,
    )

    st.subheader("Processing settings")
    has_tesseract = tesseract_cmd() is not None
    engine = st.radio(
        "OCR engine", list(OCR_NAMES), format_func=OCR_NAMES.get, horizontal=True,
        index=list(OCR_NAMES).index(ocr_engine()),
        help="Tesseract is fast on CPU. EasyOCR is a deep-learning OCR (English + Malay), "
             "about 40× slower on CPU. Used for images and scanned PDF pages.",
    )
    if engine == "tesseract" and not has_tesseract:
        st.warning("Tesseract is not installed, so EasyOCR will be used.")
        engine = "easyocr"
    ner_mode = st.radio(
        "NER mode", list(NER_MODE_NAMES), format_func=NER_MODE_NAMES.get,
        help="Which entity recogniser to run on new documents. Rules = regex + Malaysian place "
             "gazetteer + merchant layout rule; spaCy = en_core_web_sm; Hybrid = both, rules win on overlap.",
    )
    dms.ocr_engine, dms.ner_mode = engine, ner_mode

    if files and st.button("Process uploads", type="primary"):
        UPLOADS.mkdir(parents=True, exist_ok=True)
        progress = st.progress(0.0)
        added, failed = [], []
        for i, f in enumerate(files, 1):
            path = UPLOADS / f.name
            path.write_bytes(f.getbuffer())
            with st.spinner(f"Reading {f.name}…"):
                try:
                    added.append(dms.ingest(path))
                except Exception as error:  # one unreadable file should not stop the rest
                    failed.append((f.name, str(error) or type(error).__name__))
            progress.progress(i / len(files))
        st.session_state["just_added"] = (added, failed)  # shown above the tabs
        st.success(f"Processed {len(added)} of {len(files)} document(s).")

    if SAMPLES.exists() and st.button("Load sample receipts"):
        try:
            with st.spinner("Running OCR and NER on the samples (first run downloads models)…"):
                ids = dms.ingest_folder(SAMPLES)
        except Exception as error:  # e.g. a missing OCR or NER model: say so instead of a traceback
            st.error(f"Could not load the samples: {str(error) or type(error).__name__}")
        else:
            st.session_state["just_added"] = (ids, [])
            st.success(f"Loaded {len(ids)} sample document(s).")

    n_docs = len(dms.store.documents())
    if n_docs and st.button("Re-run NER on all documents",
                            help="Re-extract entities from the stored text with the NER mode above. "
                                 "Does not run OCR again."):
        try:
            with st.spinner(f"Re-running NER ({NER_MODE_NAMES[ner_mode]})…"):
                n = dms.rerun_ner()
        except Exception as error:  # rerun_ner keeps any document it could not re-run
            st.error(f"Re-running NER stopped: {str(error) or type(error).__name__}. "
                     "Documents not re-run yet are kept as they were.")
        else:
            st.success(f"Re-ran NER on {n} document(s).")

    has_bert = (BERT_DIR / "config.json").exists()
    show_bert = st.toggle(
        "Compare with DistilBERT", value=False, disabled=not has_bert,
        help="Also show the key fields predicted by DistilBERT fine-tuned on SROIE receipts."
             if has_bert else "Run scripts/finetune_distilbert.py first.",
    )
    known_merchants = dms.merchant_list()
    fix_merchants = st.toggle(
        "Correct merchant names", value=True,
        help=f"OCR often gets one letter of a merchant name wrong. If the name read is at least "
             f"90 % similar to one of the {len(known_merchants)} known merchants, show the known "
             f"spelling. Merchant names you correct by hand are added to the known list.",
    )
    merchants = known_merchants if fix_merchants else None

    n_docs = len(dms.store.documents())
    st.caption(f"{n_docs} document(s) in the database")
    if "cleared" in st.session_state:  # set just before the rerun that follows clearing
        st.success(f"Deleted {st.session_state.pop('cleared')} document(s). "
                   "Use **Load sample receipts** to bring the samples back.")
    # Two-step clear, like a single delete: the first click only asks for confirmation.
    if n_docs and st.session_state.get("confirm_clear"):
        st.warning(f"Delete all {n_docs} document(s) and everything extracted from them? "
                   "This cannot be undone. The original files stay on disk.")
        yes, no = st.columns(2)
        yes.button("Yes, delete all", type="primary", on_click=clear_all_documents)
        no.button("Cancel", key="clear-cancel", on_click=drop_state, args=("confirm_clear",))
    elif n_docs:
        st.button("🗑️ Clear all documents", help="Empty the database, e.g. to start a demo from scratch.",
                  on_click=set_state, args=("confirm_clear", True))
    st.divider()
    st.markdown("**Colour key**")
    st.markdown(
        f'<span style="{MATCH_STYLE}border-radius:3px;padding:0 4px;margin:2px;display:inline-block">'
        f'Search match</span> = the entity that matches your search',
        unsafe_allow_html=True,
    )
    st.markdown(
        " ".join(
            f'<span style="background:{c};color:#111;border-radius:3px;padding:0 4px;'
            f'margin:2px;display:inline-block" title="{LABELS[l]}">{l}</span>'
            for l, c in COLOURS.items()
        ),
        unsafe_allow_html=True,
    )


def typed_amount(value: str) -> float | None:
    """A total as a person types it: '302.10', 'RM 1,302.1', '302' -> a number; anything else -> None."""
    plain = re.sub(r"(?i)rm|,|\s", "", value)
    try:
        return round(float(plain), 2) if plain else None
    except ValueError:
        return amount(value)


def save_corrections(doc_id: int, auto: dict, boxes: dict[str, str], error_key: str) -> None:
    """Save callback of the corrections form: `boxes` maps each field to its text box's key."""
    new = {field: st.session_state[box] for field, box in boxes.items()}
    total = new["total"].strip()
    if total and typed_amount(total) is None:
        st.session_state[error_key] = "Total must be an amount such as 42.19."
        return
    if total:
        new["total"] = f"{typed_amount(total):.2f}"
    # keep only real changes, so a later re-run of NER can still improve the rest
    dms.store.set_field_edits(doc_id, {f: v for f, v in new.items()
                                       if v.strip() and v.strip() != (auto[f] or "")})


def correct_fields_form(doc_id, text, entities, fields, edited, key):
    """Let the user fix key fields the system read wrongly. Corrections are stored per document."""
    auto = receipt_fields(text, entities, merchants)
    # The current value is part of each box's key, so the boxes refill after Save or Undo.
    boxes = {field: f"correct-{key}-{doc_id}-{field}-{fields[field]}" for _, field in KEY_FIELDS}
    error_key = f"correct-error-{key}-{doc_id}"
    with st.form(f"correct-{key}-{doc_id}", border=False):
        st.caption("Change any value that was read wrongly, then click **Save**. "
                   "Empty a box to go back to the value the system found.")
        for name, field in KEY_FIELDS:
            st.text_input(name, value=fields[field] or "", key=boxes[field])
        save, undo = st.columns(2)
        save.form_submit_button("Save", type="primary", on_click=save_corrections,
                                args=(doc_id, auto, boxes, error_key))
        if edited:
            undo.form_submit_button("Undo my corrections", on_click=dms.store.set_field_edits,
                                    args=(doc_id, {}))
        if error_key in st.session_state:
            st.error(st.session_state.pop(error_key))


def show_document(doc_id, text, matched, entities, path, filename, method, mode, show_all, key):
    fields, edited = key_fields(doc_id, text, entities)
    for col, (name, field) in zip(st.columns(4), KEY_FIELDS):
        known = field == "company" and fields["company_as_read"]
        col.caption(name + (" · ✏️ corrected" if field in edited else " · 🔤 known merchant" if known else ""))
        col.markdown(f"**{one_line(fields[field])}**")
        if known:
            col.caption(f"OCR read: {one_line(fields['company_as_read'])}",
                        help="The name read was very close to a known merchant, so the known "
                             "spelling is shown. Turn off **Correct merchant names** in the sidebar "
                             "to see names exactly as read.")
    with st.popover("✏️ Correct key fields"):
        correct_fields_form(doc_id, text, entities, fields, edited, key)
    if show_bert:
        predicted = bert_fields(text)
        for col, (name, field) in zip(st.columns(4), [("DistilBERT merchant", "company"),
                                                     ("DistilBERT date", "date"),
                                                     ("DistilBERT total", "total"),
                                                     ("DistilBERT address", "address")]):
            col.caption(name)
            col.markdown(one_line(predicted.get(field)))

    left, right = st.columns([3, 2])
    with left:
        highlighted, raw = st.tabs(["Highlighted", "Raw text"])
        with highlighted:
            # st.html keeps the receipt's line breaks (st.markdown would collapse them)
            st.html(highlight_html(text, matched, entities if show_all else []))
        with raw:
            st.caption(f"Read by: **{method or 'unknown'}** · NER mode: "
                       f"**{NER_MODE_NAMES.get(mode, mode or 'unknown')}** · {len(text)} characters")
            st.code(text, language=None)
    with right:
        original, suffix = Path(path), Path(path).suffix.lower()
        if suffix == ".txt":
            st.caption("📄 Plain-text file: the original is shown under **Raw text**.")
        elif not original.exists():
            st.caption("The original file is no longer on disk, so it cannot be shown.")
        elif suffix in IMAGE_EXTS:
            st.image(path, caption=filename)  # shrinks to the column width by default
        elif suffix == ".pdf":
            png, pages = pdf_first_page(path, original.stat().st_mtime)
            st.image(png, caption=f"{filename} · page 1 of {pages}" if pages > 1 else filename)
        table = pd.DataFrame([{"Entity": e.text, "Type": e.label, "Found by": e.source} for e in entities])
        st.dataframe(table, hide_index=True, use_container_width=True)
        st.download_button("Download entities (CSV)", csv_bytes(table),
                           file_name=f"{Path(filename).stem}_entities.csv", mime="text/csv",
                           key=f"dl-{key}-{doc_id}")


# ---- main: search, browse and evaluation ------------------------------------
st.title("🧾 Receipt & Invoice DMS")

if "just_added" in st.session_state:  # what the last upload found, until the user closes it
    added, failed = st.session_state["just_added"]
    with st.container(border=True):
        head, close = st.columns([6, 1], vertical_alignment="center")
        head.markdown(f"**✅ Added {len(added)} document(s).** This is what was read from each one. "
                      "All documents are listed under **Browse documents**.")
        close.button("Close", key="close-just-added", on_click=drop_state, args=("just_added",))
        found = []
        for doc_id in added:
            row = dms.store.document(doc_id)
            if row is None:  # deleted or re-processed since
                continue
            fields, _ = key_fields(doc_id, row["text"], dms.store.entities(doc_id))
            found.append({"Document": row["filename"], **{name: one_line(fields[f]) for name, f in KEY_FIELDS}})
        if found:
            st.dataframe(pd.DataFrame(found), hide_index=True, use_container_width=True)
        for name, error in failed:
            st.error(f"Could not read **{name}**: {error}")

search_tab, browse_tab, eval_tab = st.tabs(["Search", "Browse documents", "Evaluation"])

with search_tab:
    c1, c2, c3 = st.columns([3, 2, 1], vertical_alignment="bottom")
    query = c1.text_input("Search for an entity", placeholder="e.g. Kuala Lumpur, MUTIARA MART, 03/11/2026")
    label = c2.selectbox("Entity type", ["Any", *LABELS], format_func=lambda l: l if l == "Any" else f"{l} – {LABELS[l]}")
    # Clicking the button commits the typed text and reruns the page, so the search below picks it up.
    c3.button("Search", type="primary", use_container_width=True)
    st.caption("Type a name, place, date or amount, then press **Enter** or click **Search**.")
    show_all = st.toggle("Colour all entities", value=True, help="Also colour the other entities in each document")

    if query:
        result = dms.search(query, None if label == "Any" else label)
        {"exact": st.success, "fuzzy": st.warning, "similar": st.warning}.get(
            result.match_type, st.error)(result.message)

        if result.hits:
            docs = {d["id"]: d for d in dms.store.documents()}
            rows = []
            for hit in result.hits:
                fields, _ = key_fields(hit.doc_id, hit.text, hit.entities)
                for ent in hit.matched:
                    rows.append({"Query": query, "Match type": result.match_type, "Document": hit.filename,
                                 "Matched entity": ent.text, "Type": ent.label, "Score": round(hit.score, 3),
                                 **{name: one_line(fields[f]) for name, f in KEY_FIELDS}})

            scores, export = st.columns([3, 1])
            with scores:
                st.caption(MATCH_SCORE_HELP[result.match_type])
                st.dataframe(
                    pd.DataFrame([{"Entity": t, "Type": l, "Score": s} for t, l, s in result.terms]),
                    hide_index=True, use_container_width=True,
                    column_config={"Score": st.column_config.ProgressColumn(
                        "Score", min_value=0.0, max_value=1.0, format="%.2f")},
                )
            export.download_button("Download results (CSV)", csv_bytes(pd.DataFrame(rows)),
                                   file_name="search_results.csv", mime="text/csv", type="primary")
            st.markdown(
                f'<span style="{MATCH_STYLE}border-radius:3px;padding:0 4px">Bold yellow</span> '
                "marks the entity that matches your search. Other colours are the other entities "
                "found in the document (see the colour key in the sidebar).",
                unsafe_allow_html=True,
            )

            for hit in result.hits:
                found = ", ".join(sorted({e.text for e in hit.matched}))
                doc = docs.get(hit.doc_id)
                with st.expander(f"📄 {hit.filename} — {found} · score {hit.score:.2f}", expanded=True):
                    show_document(hit.doc_id, hit.text, hit.matched, hit.entities, hit.path, hit.filename,
                                  doc["method"] if doc else "", doc["ner_mode"] if doc else "", show_all, "search")

SORT_OPTIONS = {
    "Order added": ("ID", True),
    "Receipt date (newest first)": ("_date", False),
    "Receipt date (oldest first)": ("_date", True),
    "Total (highest first)": ("_total", False),
    "Merchant (A–Z)": ("Merchant", True),
}
TECH_COLUMNS = ["ID", "Read by", "NER mode", "Entities"]

with browse_tab:
    if "deleted" in st.session_state:  # set just before the rerun that follows a delete
        st.toast(f"Deleted {st.session_state.pop('deleted')}")
    docs = dms.store.documents()
    if not docs:
        st.info("No documents yet. Upload some, or click **Load sample receipts** in the sidebar.")
    else:
        rows, details = [], {}
        for doc in docs:
            row = dms.store.document(doc["id"])
            ents = dms.store.entities(doc["id"])
            details[doc["id"]] = (row, ents)
            fields, edited = key_fields(doc["id"], row["text"], ents)
            rows.append({"ID": doc["id"], "Document": doc["filename"],
                         **{name: one_line(fields[f]) for name, f in KEY_FIELDS},
                         "Corrected": ", ".join(name for name, f in KEY_FIELDS if f in edited),
                         "Read by": doc["method"] or "unknown",
                         "NER mode": NER_MODE_NAMES.get(doc["ner_mode"], "unknown"), "Entities": len(ents)})
        summary = pd.DataFrame(rows)
        # Sortable versions of the date and total; receipts write dates in many formats.
        summary["_date"] = pd.to_datetime(summary["Date"].where(summary["Date"] != "—"),
                                          dayfirst=True, format="mixed", errors="coerce")
        summary["_total"] = summary["Total (RM)"].map(lambda v: amount(v) if v != "—" else None)

        f1, f2, f3 = st.columns([2, 2, 1.4])
        keyword = f1.text_input("Find documents", placeholder="Merchant, place or file name")
        dated = summary["_date"].dropna()
        first_day, last_day = (dated.min().date(), dated.max().date()) if not dated.empty else (None, None)
        day_range = (f2.date_input("Receipt date between", value=(first_day, last_day), format="DD/MM/YYYY")
                     if first_day else ())
        sort_by = f3.selectbox("Sort by", list(SORT_OPTIONS))

        shown = summary
        if keyword.strip():
            words = keyword.strip().lower()
            shown = shown[shown[["Document", "Merchant", "Location"]]
                          .apply(lambda col: col.str.lower().str.contains(words, regex=False)).any(axis=1)]
        # Only filter by date once the user narrows the range, so undated receipts are not hidden by default.
        if len(day_range) == 2 and (day_range[0] > first_day or day_range[1] < last_day):
            start, end = pd.Timestamp(day_range[0]), pd.Timestamp(day_range[1])
            shown = shown[shown["_date"].between(start, end)]
            st.caption("Receipts with no readable date are hidden while a date range is set.")
        column, ascending = SORT_OPTIONS[sort_by]
        shown = shown.sort_values(column, ascending=ascending, na_position="last", kind="stable")

        totals = shown["_total"].dropna()
        m1, m2, m3 = st.columns(3)
        m1.metric("Documents shown", f"{len(shown)} of {len(summary)}")
        m2.metric("Total spend", f"RM {totals.sum():,.2f}")
        m3.metric("Average per receipt", f"RM {totals.mean():,.2f}" if len(totals) else "—")
        if len(totals) < len(shown):
            st.caption(f"{len(shown) - len(totals)} document(s) have no total, so they are not counted above.")

        show_tech = st.toggle("Show technical details",
                              help="Also show the record ID, how the text was read (OCR or PDF text), "
                                   "which NER mode was used and how many entities were found.")
        columns = ["Document", *(name for name, _ in KEY_FIELDS)]
        if summary["Corrected"].any():
            columns.append("Corrected")
        if show_tech:
            columns = ["ID", *columns, *TECH_COLUMNS[1:]]
        if shown.empty:
            st.info("No documents match these filters.")
        else:
            st.dataframe(shown[columns], hide_index=True, use_container_width=True)

        export = shown[[c for c in summary.columns if not c.startswith("_")]]
        entity_rows = [{"Document": details[i][0]["filename"], "Entity": e.text, "Type": e.label,
                        "Found by": e.source, "Start": e.start, "End": e.end}
                       for i in map(int, shown["ID"]) for e in details[i][1]]
        e1, e2, _ = st.columns([1, 1, 2])
        e1.download_button("Export key fields (CSV)", csv_bytes(export), file_name="documents.csv",
                           mime="text/csv", help="Exports the documents shown above.")
        e2.download_button("Export entities (CSV)", csv_bytes(pd.DataFrame(entity_rows)),
                           file_name="entities.csv", mime="text/csv", help="Exports the documents shown above.")

        for doc_id in map(int, shown["ID"]):  # plain ints: sqlite3 rejects numpy integers
            row, ents = details[doc_id]
            with st.expander(f"#{doc_id} {row['filename']}"):
                show_document(doc_id, row["text"], [], ents, row["path"], row["filename"],
                              row["method"], row["ner_mode"], True, "browse")
                # Two-step delete: the first click only asks for confirmation.
                if st.session_state.get("confirm_delete") == doc_id:
                    st.warning(f"Delete **{row['filename']}** and its extracted entities? This cannot be undone.")
                    yes, no, _ = st.columns([1, 1, 1])
                    yes.button("Yes, delete", type="primary", key=f"del-yes-{doc_id}",
                               on_click=delete_document, args=(doc_id, row["filename"]))
                    no.button("Cancel", key=f"del-no-{doc_id}", on_click=drop_state, args=("confirm_delete",))
                else:
                    st.button("🗑️ Delete", key=f"del-{doc_id}", on_click=set_state,
                              args=("confirm_delete", doc_id))


# ---- evaluation ---------------------------------------------------------------
VARIANT_NAMES = {"rules": "Rules", "model": "spaCy model", "hybrid": "Hybrid", "distilbert": "DistilBERT"}
# Validated categorical slots 1–3 (blue, orange, aqua), fixed per variant so colours never move.
VARIANT_COLOURS = ["#257de0", "#f47230", "#00b894", "#f2a600"]


RUN_SOURCES = {"gold": "Gold text (no OCR)", "tesseract": "Tesseract OCR", "easyocr": "EasyOCR",
               "baseline": "Baseline, gold text"}


def run_title(name: str) -> str:
    """'tesseract_test' -> 'Tesseract OCR · test split · 188 receipts'.
    'distilbert_gold_test' -> 'DistilBERT vs rules · Gold text (no OCR) · test split · 188 receipts'."""
    prefix = []
    if name.startswith("distilbert_"):
        prefix, name_rest = ["DistilBERT vs rules"], name.removeprefix("distilbert_")
    else:
        name_rest = name
    source, _, split = name_rest.partition("_")
    parts = prefix + [RUN_SOURCES.get(source, source)]
    if split.startswith(("dev", "test")):
        parts.append(f"{split.split('_')[0]} split")
    if name.endswith("_merchants"):
        parts.append("merchant names corrected")
    summary = RESULTS / f"summary_{name}.md"
    if summary.exists():
        count = re.search(r"(\d+) receipts", summary.read_text(encoding="utf-8").splitlines()[0])
        if count:
            parts.append(f"{count.group(1)} receipts")
    return " · ".join(parts)


def metric_rows(data: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(one row per variant and field, one row per variant) from a metrics_*.json file."""
    variants = {k: v for k, v in data.items()
                if isinstance(v, dict) and any(isinstance(x, dict) and "f1" in x for x in v.values())}
    if not variants:  # a single-variant file
        variants = {"model": data}
    fields, overall = [], []
    for variant, values in variants.items():
        name = VARIANT_NAMES.get(variant, variant.replace("_", " ").title())
        for field, m in values.items():
            if isinstance(m, dict) and "f1" in m:
                fields.append({"Variant": name, "Field": field, "Precision": m["precision"],
                               "Recall": m["recall"], "F1": m["f1"], "Labelled": m.get("labelled"),
                               "Predicted": m.get("predicted"), "Correct": m.get("correct")})
        # scripts/evaluate_distilbert.py averages company, date and total only
        macro = values.get("macro_f1", values.get("macro_f1_company_date_total"))
        overall.append({"Variant": name, "key": variant, "Macro F1": macro,
                        "ms / receipt": values.get("ms_per_receipt"),
                        "Company near-match recall": values.get("company_near_match_recall")})
    return pd.DataFrame(fields), pd.DataFrame(overall)


with eval_tab:
    runs = sorted(p.stem.removeprefix("metrics_") for p in RESULTS.glob("metrics_*.json"))
    if not runs:
        st.info("No evaluation results yet. Run `python scripts/evaluate.py` first.")
    else:
        st.caption("Key-field extraction on the SROIE receipt dataset (merchant, date, total, location), "
                   "scored against the labelled answers. Produced by scripts/evaluate.py "
                   "and scripts/evaluate_distilbert.py.")
        default = runs.index("tesseract_test") if "tesseract_test" in runs else 0
        run = st.selectbox("Evaluation run", runs, index=default, format_func=run_title)
        by_field, overall = metric_rows(json.loads((RESULTS / f"metrics_{run}.json").read_text(encoding="utf-8")))
        is_bert_run = run.startswith("distilbert_")
        if is_bert_run:
            st.caption("Produced by scripts/evaluate_distilbert.py. Macro F1 here averages company, date and "
                       "total only: DistilBERT predicts the full address, the rules a town (location), "
                       "so those two fields are not compared.")

        macro_label = "macro F1 (company, date, total)" if is_bert_run else "macro F1"
        for col, r in zip(st.columns(len(overall)), overall.itertuples()):
            col.metric(f"{r.Variant} · {macro_label}", "—" if pd.isna(r[3]) else f"{r[3]:.3f}")
            if not pd.isna(r[4]):
                col.caption(f"{r[4]:.1f} ms per receipt")

        if not by_field.empty:
            order = list(overall["Variant"])
            chart = (
                alt.Chart(by_field)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x=alt.X("Field:N", title=None, sort=list(dict.fromkeys(by_field["Field"])),
                            axis=alt.Axis(labelAngle=0)),
                    xOffset=alt.XOffset("Variant:N", sort=order, scale=alt.Scale(paddingInner=0.08)),
                    y=alt.Y("F1:Q", scale=alt.Scale(domain=[0, 1]), title="F1"),
                    color=alt.Color("Variant:N", sort=order,
                                    scale=alt.Scale(domain=order, range=VARIANT_COLOURS[:len(order)]),
                                    legend=alt.Legend(orient="top", title=None)),
                    tooltip=["Variant", "Field", alt.Tooltip("Precision:Q", format=".3f"),
                             alt.Tooltip("Recall:Q", format=".3f"), alt.Tooltip("F1:Q", format=".3f")],
                )
                .properties(height=320, title="F1 by field")
            )
            st.altair_chart(chart, use_container_width=True)

            st.markdown("**Precision, recall and F1 by field**")
            st.dataframe(by_field, hide_index=True, use_container_width=True,
                         column_config={c: st.column_config.NumberColumn(format="%.3f")
                                        for c in ("Precision", "Recall", "F1")})

        st.markdown("**Error explorer**")
        # evaluate.py writes one errors file per variant; evaluate_distilbert.py one file with a variant column
        shared_errors = RESULTS / f"errors_{run}.csv"
        if shared_errors.exists():
            all_errors = pd.read_csv(shared_errors, dtype=str).fillna("")
            variants = [k for k in overall["key"] if k in set(all_errors["variant"])]
        else:
            variants = [k for k in overall["key"] if (RESULTS / f"errors_{run}_{k}.csv").exists()]
        if not variants:
            st.caption("No error file for this run.")
        else:
            v1, v2 = st.columns(2)
            variant = v1.selectbox("Variant", variants, format_func=lambda k: VARIANT_NAMES.get(k, k))
            if shared_errors.exists():
                errors = all_errors[all_errors["variant"] == variant].drop(columns="variant")
            else:
                errors = pd.read_csv(RESULTS / f"errors_{run}_{variant}.csv", dtype=str).fillna("")
            field = v2.selectbox("Field", ["All", *sorted(errors["field"].unique())])
            if field != "All":
                errors = errors[errors["field"] == field]
            st.caption(f"{len(errors)} receipt field(s) where the prediction differs from the label.")
            st.dataframe(errors.rename(columns=str.capitalize), hide_index=True, use_container_width=True)
            st.download_button("Download errors (CSV)", csv_bytes(errors),
                               file_name=f"errors_{run}_{variant}.csv", mime="text/csv")
