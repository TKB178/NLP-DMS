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
from dms.fields import receipt_fields
from dms.highlight import COLOURS, highlight_html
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


dms = get_dms()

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
        for i, f in enumerate(files, 1):
            path = UPLOADS / f.name
            path.write_bytes(f.getbuffer())
            with st.spinner(f"Reading {f.name}…"):
                dms.ingest(path)
            progress.progress(i / len(files))
        st.success(f"Processed {len(files)} document(s).")

    if SAMPLES.exists() and st.button("Load sample receipts"):
        with st.spinner("Running OCR and NER on the samples (first run downloads models)…"):
            n = len(dms.ingest_folder(SAMPLES))
        st.success(f"Loaded {n} sample document(s).")

    n_docs = len(dms.store.documents())
    if n_docs and st.button("Re-run NER on all documents",
                            help="Re-extract entities from the stored text with the NER mode above. "
                                 "Does not run OCR again."):
        with st.spinner(f"Re-running NER ({NER_MODE_NAMES[ner_mode]})…"):
            n = dms.rerun_ner()
        st.success(f"Re-ran NER on {n} document(s).")

    has_bert = (BERT_DIR / "config.json").exists()
    show_bert = st.toggle(
        "Compare with DistilBERT", value=False, disabled=not has_bert,
        help="Also show the key fields predicted by DistilBERT fine-tuned on SROIE receipts."
             if has_bert else "Run scripts/finetune_distilbert.py first.",
    )

    st.caption(f"{len(dms.store.documents())} document(s) in the database")
    st.divider()
    st.markdown("**Entity colours**")
    st.markdown(
        " ".join(
            f'<span style="background:{c};color:#111;border-radius:3px;padding:0 4px;'
            f'margin:2px;display:inline-block" title="{LABELS[l]}">{l}</span>'
            for l, c in COLOURS.items()
        ),
        unsafe_allow_html=True,
    )


def show_document(doc_id, text, matched, entities, path, filename, method, mode, show_all, key):
    fields = receipt_fields(text, entities)
    for col, (name, field) in zip(st.columns(4), KEY_FIELDS):
        col.caption(name)
        col.markdown(f"**{one_line(fields[field])}**")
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
        if Path(path).suffix.lower() in IMAGE_EXTS and Path(path).exists():
            st.image(path, caption=filename)  # shrinks to the column width by default
        table = pd.DataFrame([{"Entity": e.text, "Type": e.label, "Found by": e.source} for e in entities])
        st.dataframe(table, hide_index=True, use_container_width=True)
        st.download_button("Download entities (CSV)", csv_bytes(table),
                           file_name=f"{Path(filename).stem}_entities.csv", mime="text/csv",
                           key=f"dl-{key}-{doc_id}")


# ---- main: search, browse and evaluation ------------------------------------
st.title("🧾 Receipt & Invoice DMS")
search_tab, browse_tab, eval_tab = st.tabs(["Search", "Browse documents", "Evaluation"])

with search_tab:
    c1, c2 = st.columns([3, 2])
    query = c1.text_input("Search for an entity", placeholder="e.g. Kuala Lumpur, MUTIARA MART, 03/11/2026")
    label = c2.selectbox("Entity type", ["Any", *LABELS], format_func=lambda l: l if l == "Any" else f"{l} – {LABELS[l]}")
    show_all = st.toggle("Colour all entities", value=True, help="Also colour the other entities in each document")

    if query:
        result = dms.search(query, None if label == "Any" else label)
        {"exact": st.success, "fuzzy": st.warning, "similar": st.warning}.get(
            result.match_type, st.error)(result.message)

        if result.hits:
            docs = {d["id"]: d for d in dms.store.documents()}
            rows = []
            for hit in result.hits:
                fields = receipt_fields(hit.text, hit.entities)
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

            for hit in result.hits:
                found = ", ".join(sorted({e.text for e in hit.matched}))
                doc = docs.get(hit.doc_id)
                with st.expander(f"📄 {hit.filename} — {found} · score {hit.score:.2f}", expanded=True):
                    show_document(hit.doc_id, hit.text, hit.matched, hit.entities, hit.path, hit.filename,
                                  doc["method"] if doc else "", doc["ner_mode"] if doc else "", show_all, "search")

with browse_tab:
    docs = dms.store.documents()
    if not docs:
        st.info("No documents yet. Upload some, or click **Load sample receipts** in the sidebar.")
    else:
        summary, all_entities = [], []
        for doc in docs:
            row = dms.store.document(doc["id"])
            ents = dms.store.entities(doc["id"])
            fields = receipt_fields(row["text"], ents)
            summary.append({"ID": doc["id"], "Document": doc["filename"], "Read by": doc["method"] or "unknown",
                            "NER mode": NER_MODE_NAMES.get(doc["ner_mode"], "unknown"),
                            **{name: one_line(fields[f]) for name, f in KEY_FIELDS},
                            "Entities": len(ents)})
            all_entities += [{"Document": doc["filename"], "Entity": e.text, "Type": e.label,
                              "Found by": e.source, "Start": e.start, "End": e.end} for e in ents]
        summary = pd.DataFrame(summary)
        st.dataframe(summary, hide_index=True, use_container_width=True)
        e1, e2, _ = st.columns([1, 1, 2])
        e1.download_button("Export key fields (CSV)", csv_bytes(summary), file_name="documents.csv",
                           mime="text/csv")
        e2.download_button("Export all entities (CSV)", csv_bytes(pd.DataFrame(all_entities)),
                           file_name="entities.csv", mime="text/csv")

    for doc in docs:
        with st.expander(f"#{doc['id']} {doc['filename']}"):
            row = dms.store.document(doc["id"])
            ents = dms.store.entities(doc["id"])
            show_document(doc["id"], row["text"], [], ents, row["path"], row["filename"],
                          row["method"], row["ner_mode"], True, "browse")
            if st.button("Delete", key=f"del-{doc['id']}"):
                dms.store.delete_document(doc["id"])
                st.rerun()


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
