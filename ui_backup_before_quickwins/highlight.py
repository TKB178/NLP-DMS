"""Render a document's text as HTML with its entities highlighted."""

from __future__ import annotations

from html import escape

from dms.ner import Entity

COLOURS = {
    "ORG": "#dbeafe", "LOC": "#dcfce7", "DATE": "#fef3c7", "MONEY": "#fce7f3",
    "INVOICE_NO": "#ede9fe", "REG_NO": "#e0e7ff", "PHONE": "#ccfbf1", "PERSON": "#ffedd5",
}
MATCH_STYLE = "background:#facc15;color:#111;font-weight:700;outline:2px solid #ca8a04;"


def highlight_html(text: str, matched: list[Entity], others: list[Entity] = ()) -> str:
    """Matched entities get a strong highlight; `others` get a faint per-label colour."""
    matched_spans = {(e.start, e.end) for e in matched}
    spans = {(e.start, e.end): e for e in others}
    spans.update({(e.start, e.end): e for e in matched})

    out, pos = [], 0
    for (start, end), ent in sorted(spans.items()):
        if start < pos:  # overlaps something already drawn
            continue
        out.append(escape(text[pos:start]))
        if (start, end) in matched_spans:
            style = MATCH_STYLE
        else:
            style = f"background:{COLOURS.get(ent.label, '#e5e7eb')};color:#111;"
        out.append(
            f'<mark style="{style}border-radius:3px;padding:0 2px" title="{escape(ent.label)}">'
            f"{escape(text[start:end])}"
            f'<sup style="font-size:0.6em;opacity:0.7"> {escape(ent.label)}</sup></mark>'
        )
        pos = end
    out.append(escape(text[pos:]))
    return (
        '<pre style="white-space:pre-wrap;font-family:Consolas,monospace;'
        'font-size:0.9em;line-height:1.6">' + "".join(out) + "</pre>"
    )
