---
title: Receipt DMS
emoji: 🧾
colorFrom: yellow
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: Receipt & invoice search with named entity recognition
---

# Receipt & Invoice DMS with Named Entity Recognition

BMDS2123 NLP assignment. Upload receipts and invoices (images, PDFs, text): the app
reads them with OCR, finds named entities (merchant, date, total, place, …), stores
them, and lets you search by entity. When nothing matches exactly it falls back to
fuzzy matching, then to semantically similar entities.

Nine fictional sample receipts are already loaded. Try searching **Johor Bahru**.

Documents you upload are kept only until the Space restarts.
