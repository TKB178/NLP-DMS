# Receipt and Invoice DMS with Named Entity Recognition

A Document Management System that reads
receipts and invoices (images, PDFs, text), finds named entities in them,
stores them in a database, and lets the user search by entity. Results are
shown with the entity highlighted. When the query isn't in the database, the
system returns documents with a *similar* entity instead (e.g. searching
"Johor Bahru" returns receipts from "Kuala Lumpur").

- **Live app:** <https://receipt-dms.streamlit.app> (the Streamlit UI, see [Public hosting](#public-hosting-streamlit-community-cloud))
- **Report:** [Word](docs/BMDS2123%20NLP%20202609%20-%20Report.docx) ·
  [PDF](docs/BMDS2123%20NLP%20202609%20-%20Report.pdf); the 
  [specification](docs/BMDS2123%20NLP%20202609%20-%20Assignment%20Specifications.md) and
  [rubric](docs/BMDS2123%20NLP%20202609%20-%20Assignment%20Rubric.md) are in `docs/` too.

## Quick start (Windows PowerShell)

```powershell
winget install UB-Mannheim.TesseractOCR              # OCR engine (needs admin approval)
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m spacy download en_core_web_sm
.\.venv\Scripts\python scripts\make_samples.py      # fictional sample receipts
.\.venv\Scripts\python -m streamlit run app.py       # then "Load sample receipts"
```

The first run downloads the spaCy and sentence-transformer models (~150 MB).
OCR uses **Tesseract** when it is installed, otherwise **EasyOCR** (downloads ~100 MB of
models, ~40× slower on CPU). Force one with `$env:DMS_OCR = "easyocr"` (or `"tesseract"`).
Use Python 3.12; the pinned torch 2.4 has no wheels for newer Pythons.

**"An Application Control policy has blocked this file"** — Windows 11 Smart App
Control is refusing a freshly downloaded DLL (seen with torch 2.15). If Python
already has a working torch installed, create the venv with
`--system-site-packages` so it reuses that torch instead of downloading a new one,
and keep the versions in `requirements.txt` (newer sentence-transformers,
transformers and opencv pull in packages that need a newer torch or numpy 2).

Command line instead of the UI:

```powershell
.\.venv\Scripts\python -m dms.cli ingest data\samples
.\.venv\Scripts\python -m dms.cli search "Johor Bahru"
.\.venv\Scripts\python -m dms.cli list
```

Tests: `.\.venv\Scripts\python -m pytest`

### Second UI: Thermal (web)

An alternative to the Streamlit app, with the same features on a hand-built page:
search with the exact → fuzzy → semantic cascade shown step by step, a *similarity
orbit* that plots the entities nearest the query (distance = 1 − score), results
printed as thermal receipts with the match highlighted, an archive with spend
statistics, key-field correction, upload, settings and the SROIE evaluation.

```powershell
.\.venv\Scripts\python web_app.py                  # then open http://localhost:8600
```

Or, straight after cloning, one command that sets everything up on the first run
(Python 3.12 must be installed) and then starts Thermal and opens the browser:

```powershell
powershell -ExecutionPolicy Bypass -File .\run_thermal.ps1
```

`-Port 8700` and `-Db data\demo.sqlite3` are passed on to `web_app.py`.

`web_app.py` is a small JSON API on Tornado (installed with Streamlit, so nothing
new to install) in front of the same `dms` package; the page is plain HTML, CSS and
JavaScript in `web/`. It uses the same database as the Streamlit app
(`data/dms.sqlite3`); pass `--db other.sqlite3` to use another. It listens on this
computer only. Fonts come from Google Fonts and fall back to system fonts offline.
Keyboard: **Ctrl K** or **/** jumps to search, **Esc** closes panels.

### Public hosting (Streamlit Community Cloud)

The Streamlit app runs at <https://receipt-dms.streamlit.app>. It deploys from this GitHub
repo's `master` branch at [share.streamlit.io](https://share.streamlit.io), so every push to
`master` redeploys it: main file `app.py`, Python 3.12. `packages.txt` installs Tesseract,
and the Linux-only lines in `requirements.txt` pull the CPU build of torch and the spaCy
model. The sample receipts in `data/samples/` are committed so **Load sample receipts**
works there. The DistilBERT comparison stays off (the model is not in git), and uploaded
documents are lost when the app restarts. Thermal is not hosted: it runs on your own computer.

## How it works

![Figure 1 of the report: the methodology and system architecture](docs/Figure%201%20-%20Methodology%20Diagram.png)

```
 file ──► 1. extract text ──► 2. NER ──► 3. store ──► 4. search ──► 5. highlight
          PDF text layer      rules +    SQLite:      exact
          or OCR (Tesseract   spaCy      documents,   ↓ none found
          or EasyOCR)                    entities,    fuzzy (typos / OCR errors)
                                         embeddings   ↓ none found
                                                      similar (embeddings,
                                                      same entity type)
```

| Step | Module | What it does |
|---|---|---|
| 1 | `dms/extract.py` | Text from `.txt`, PDF text layer, or OCR for images and scanned PDF pages: Tesseract (default) or EasyOCR, chosen with `DMS_OCR`. EasyOCR word boxes are regrouped into receipt lines. |
| 2 | `dms/ner.py` | **Hybrid NER.** Rules + a Malaysian place gazetteer catch receipt-specific entities (invoice no., SSM/SST registration no., RM amounts, phone numbers, "… SDN BHD" organisations). A **layout rule** finds the merchant: the block of name lines just above the first registration-number / address line, preferring the legal "SDN BHD" name and rejoining names split over lines. spaCy `en_core_web_sm` adds people, organisations, places and dates. Rules win on overlap. The sidebar switches between hybrid, rules only and spaCy only. A fine-tuned **DistilBERT** (`dms/bert_ner.py`) is evaluated as a fourth model and shown beside the results, but not used for search: it tags only 4 of the 8 entity types (see [Fine-tuned DistilBERT vs rules](#fine-tuned-distilbert-vs-rules)). |
| 2a | `dms/postcodes.py` | **Postcode → town.** The town printed after a 5-digit postcode ("47400 PJ", "43800 DENGKIL") becomes a `LOC` entity even when the gazetteer lacks it; lot numbers ("LOT 33198") and mile markers ("BATU 4") are skipped. The postcode is also looked up in `data/postcodes.csv` (built from SROIE dev addresses by `scripts/build_postcodes.py`) to repair a town OCR garbled ("40170 SHAN ALAM" → Shah Alam); with no town, its first two digits give the state. See [Postcode → town](#postcode--town). |
| 2b | `dms/fields.py` | Picks the receipt's key fields from its entities: merchant, date, grand total (handles "TOTAL AFTER ROUNDING", rounding adjustments, subtotal-only receipts, and ignores cash/change), location. Shown as a summary row in the UI. |
| 2c | `dms/merchants.py` | **Merchant-name correction.** A merchant name OCR nearly got right ("… SDN BND") is replaced by the closest **known merchant** when they are ≥ 90 % similar (RapidFuzz, ignoring spacing, punctuation and case). Known merchants: `data/merchants.txt` (SROIE dev labels, `scripts/build_merchants.py`) plus every merchant name the user corrects in the app. The UI marks a corrected name "🔤 known merchant" and shows what OCR read; a sidebar toggle turns it off. See [Merchant-name correction](#merchant-name-correction). |
| 3 | `dms/store.py` | SQLite tables: `documents`, `entities` (with character offsets), `entity_vectors` (one embedding per distinct entity). |
| 4 | `dms/pipeline.py`, `dms/similar.py` | Search in three steps: **exact/contains** → **fuzzy** (RapidFuzz edit similarity ≥ 85) → **semantic** (all-MiniLM-L6-v2 cosine similarity, keeping matches within 0.15 of the best). The semantic step compares only entities of the query's type (the type filter, else the type NER guesses for the query), needs a score of at least 0.3 and always keeps the closest one; when the type can't be told it compares every entity and needs at least 0.5. |
| 5 | `dms/highlight.py`, `app.py` | Streamlit UI: upload, search with optional entity-type filter, matched entities highlighted, all entities colour-coded, merchant/date/total/location summary per receipt. Sidebar picks the OCR engine (Tesseract/EasyOCR) and NER mode (hybrid/rules/spaCy), can re-run NER on stored text, and can show DistilBERT's fields alongside. Each result shows its match score and the raw extracted text (with how it was read); results, entities and key fields export to CSV. An **Evaluation** tab charts precision/recall/F1 from `results/` and lists the errors. |

### Entity types

`ORG` merchant · `LOC` location · `DATE` · `MONEY` · `INVOICE_NO` ·
`REG_NO` company/SST registration · `PHONE` · `PERSON`

## Evaluation on SROIE

**Dataset.** ICDAR 2019 SROIE task 3 (scanned Malaysian receipts labelled with
company, date, address, total). The 626 labelled receipts from the cleaned copy in
[zzzDavid/ICDAR-2019-SROIE](https://github.com/zzzDavid/ICDAR-2019-SROIE) (MIT):

```powershell
git clone --depth 1 --filter=blob:none --sparse https://github.com/zzzDavid/ICDAR-2019-SROIE.git data\sroie
git -C data\sroie sparse-checkout set data
```

**Method.** Receipts sorted by id and split 70 / 30: **dev** (438, used to study errors
and develop the rules) and **test** (188, held out, only scored at the end).
For each receipt: text → entities → key fields, compared with the labels.
Company, date and total use exact match after normalisation (as in the SROIE
competition); location counts as correct when a LOC entity appears in the labelled
address. Two text sources: the dataset's own OCR text ("gold", isolates NER
quality) and our OCR on the images (Tesseract or EasyOCR: the real end-to-end pipeline).

```powershell
.\.venv\Scripts\python scripts\evaluate.py --split dev      # or test / all
.\.venv\Scripts\python scripts\evaluate.py --split test --ocr easyocr --limit 40
```

Outputs `results/summary_*.md`, `results/metrics_*.json` and per-variant error lists
`results/errors_*.csv`.

### Results (F1)

Held-out **test** split, dataset OCR text, 188 receipts:

| Field | Rules | spaCy only | Hybrid |
|---|---|---|---|
| Company | **0.936** | 0.066 | 0.936 |
| Date | **0.995** | 0.229 | 0.995 |
| Total | **0.973** | 0.056 | 0.973 |
| Location | **0.987** | 0.085 | **0.987** |
| **Macro F1** | **0.973** | 0.109 | **0.973** |

Location was 0.871 (rules) / 0.788 (hybrid) and macro F1 0.942 / 0.922 before the
[postcode → town](#postcode--town) step.

Receipt 474's total is labelled "43.7". The scorer now reads it as written, so a
predicted 43.70 counts as correct. Scores labelled *before* in this README were measured
earlier, when that receipt's total always counted as wrong: about 0.002 lower macro F1
on 188 receipts and 0.006 lower on the first 40.

Company near-match recall (≥ 90 % character similarity, i.e. right apart from OCR
slips such as "SDN BND"): 0.952. NER + field selection takes ~1–2 ms per receipt
with rules, ~45–80 ms with spaCy.

Development history on the **dev** split (rules variant):

| Change | Company | Date | Total | Location | Macro F1 |
|---|---|---|---|---|---|
| First version (keyword lines, first money amount) | 0.560\* | 0.981\* | 0.704\* | 0.940\* | 0.796\* |
| + layout-based merchant finder, rounding / subtotal / cash rules | 0.725 | 0.976 | 0.879 | 0.966 | 0.886 |
| + more address & registration formats, names with reg. no. on the same line | 0.787 | 0.976 | 0.888 | 0.967 | 0.904 |
| + join only when a line has no name word, trim reg. no. / junk prefixes | 0.920 | 0.976 | 0.888 | 0.967 | 0.938 |
| + "ROUNDING RM x" read as the rounded total, more negative-number formats | 0.920 | 0.976 | 0.906 | 0.967 | 0.942 |
| + OCR-noise robustness (see Tesseract section below) | **0.930** | 0.976 | **0.906** | 0.967 | **0.945** |
| + postcode → town (see [Postcode → town](#postcode--town)) | **0.930** | 0.976 | **0.906** | **0.970** | **0.945** |

\* measured on all 626 receipts before the dev/test split was introduced.

### End to end: OCR engine comparison

Rules variant, F1 on the **first 40 held-out test receipts** (the same 40 for each
text source), plus Tesseract on **all 188** test receipts:

| Field | Dataset OCR text | EasyOCR | Tesseract | Tesseract, all 188 |
|---|---|---|---|---|
| Company | 0.900 | **0.575** | 0.425 | 0.489 |
| Date | 1.000 | 0.865 | **0.868** | 0.844 |
| Total | 0.950 | 0.615 | **0.900** | 0.847 |
| Location | 0.987 | 0.987 | 0.987 | 0.959 |
| **Macro F1** | **0.959** | 0.761 | **0.795** | **0.785** |
| Company near-match recall | 0.900 | **0.800** | 0.775 | 0.809 |
| OCR time per receipt (CPU) | – | 35–60 s | **~1 s** | ~1 s |

- **Tesseract is the default engine**: slightly better overall, far better on totals
  (it reads digits more reliably), and ~40× faster. EasyOCR is better on exact company
  names. Set `$env:DMS_OCR = "easyocr"` to switch.
- Tesseract settings were chosen on the first 100 *dev* receipts
  (`scripts\tune_tesseract.py`, output in `results\tesseract_tuning.md`), scored by
  mean field accuracy with the rules NER:

  | Setting | Company | Date | Total | Location | Mean field accuracy |
  |---|---|---|---|---|---|
  | **PSM 6** (one uniform block) — default | 0.510 | 0.810 | 0.707 | 0.850 | **0.720** |
  | PSM 6 + enlarge scans under 1500 px ×2 | 0.490 | 0.810 | 0.717 | 0.850 | 0.718 |
  | PSM 6 + adaptive binarisation | 0.480 | 0.720 | 0.677 | 0.790 | 0.667 |
  | PSM 4 (one column, variable sizes) | 0.470 | 0.680 | 0.646 | 0.830 | 0.657 |
  | PSM 6 + Otsu binarisation | 0.380 | 0.710 | 0.646 | 0.800 | 0.635 |

  Binarising clearly hurts; enlarging makes no real difference (−0.002), so it is
  left out as extra work for no gain. The first, unscripted run of this comparison
  gave PSM 6 0.697 and PSM 4 0.651; scores are a little higher now because the
  OCR-noise rules below were added after it.
- Rule changes for OCR noise, developed on Tesseract *dev* text (macro F1
  0.726 → 0.743), without lowering the dataset-text score (dev 0.942 → 0.945):
  OCR-garbled registration lines ("PBS 7-W"), label typos ("Conpany No"), names
  continued after "&", a legal "SDN BHD" line in the top lines preferred, and
  garbled decimals ("33,92", "68. 87").
- EasyOCR took 35–60 s per receipt on this laptop's CPU (large scans are shrunk to
  1800 px first), so only 40 receipts were run with it. OCR text is cached in
  `data/sroie_cache/<engine>/`, so re-running the evaluation is instant.

### Fine-tuned DistilBERT vs rules

A learned NER model trained on the receipts themselves, to compare with the hand-written rules
(`dms/bert_ner.py`, `scripts/finetune_distilbert.py`, `scripts/evaluate_distilbert.py`).

- **Model:** `distilbert-base-uncased` (66 M parameters) with a token-classification head,
  9 BIO labels: `O`, `B-/I-` × COMPANY, DATE, ADDRESS, TOTAL.
- **Training data:** SROIE only gives each field's *value*, not its position, so the values
  are located in the receipt text (ignoring spacing, line breaks and case; fuzzy match for
  company ≥ 90 and address ≥ 85; for the total, the amount on a TOTAL line, not on
  SUBTOTAL/CASH lines) and turned into word-level BIO tags. 381 of the 388 training receipts
  were fully located; the 7 others were skipped so a missed field isn't taught as `O`.
- **Split:** dev receipts 1–388 train, dev 389–438 validate (picks the best epoch); the
  188 test receipts were used once, for the table below.
- **Training:** PyTorch, AdamW, learning rate 5e-5 with 10 % warm-up and linear decay,
  batch 8, windows of 256 tokens (stride 64) for long receipts, only each word's first
  sub-token labelled. 4 epochs, 66 min on the laptop CPU. Validation mean (company, date,
  total, address): 0.570 → 0.780 → 0.895 → **0.900** (epoch 4 kept). Log:
  `results\distilbert_training.json`.
- **A hardware bug found on the way:** the first run's loss exploded (8.2, then 36 651) and
  scored 0 (`results\distilbert_failed_run_8_threads.json`). Gradient checks showed that on
  this laptop (Intel Core Ultra 7 155H, PyTorch 2.4 CPU) backward passes with more than one
  thread give gradients ~22× too large, while one thread is exact. Training therefore uses
  one thread (`--threads 1`); prediction (forward passes only) is unaffected.

Held-out **test** split, 188 receipts:

| Field | Rules (dataset text) | DistilBERT (dataset text) | Rules (Tesseract) | DistilBERT (Tesseract) |
|---|---|---|---|---|
| Company | **0.936** | 0.872 | **0.489** | 0.415 |
| Date | **0.995** | 0.967 | **0.844** | 0.800 |
| Total | **0.973** | 0.818 | **0.847** | 0.660 |
| **Macro F1 (company, date, total)** | **0.968** | 0.886 | **0.727** | 0.625 |
| Full address (≥ 90 % similar) | – | **0.960** | – | **0.802** |
| Company near-match recall | **0.952** | 0.888 | **0.809** | 0.745 |
| Time per receipt (CPU) | **~1 ms** | ~0.6–0.8 s | **~1 ms** | ~0.6–0.8 s |

- **The rules beat DistilBERT on every shared field**, with both text sources, and are
  hundreds of times faster. Most DistilBERT total errors are *no prediction* (36 of 49): the total
  amount often appears several times (TOTAL, CASH, GST summary) and only one is labelled,
  so the model learns to be cautious.
- **DistilBERT adds what the rules can't do: the full address** (0.960 F1), where the rules
  only find a town name.
- The app's sidebar toggle **Compare with DistilBERT** shows its fields next to the rules'.
- Full tables and errors: `results\summary_distilbert_<gold|tesseract>_test.md`,
  `errors_distilbert_*.csv`.

### Postcode → town

Location was the weakest field on test (recall 0.77): the gazetteer misses towns such
as Dengkil or Batang Berjuntai, and receipts abbreviate ("47400 PJ", "52000 KL").
Almost every Malaysian address ends "postcode town", so `dms/postcodes.py`:

1. **Reads the town printed after a postcode** as a `LOC` entity, dropping a trailing
   state ("SHAH ALAM SELANGOR D.E." → SHAH ALAM). It skips numbers that aren't
   postcodes: land-lot numbers ("LOT P.T. 33198"), mile markers ("BATU 4"), phone,
   invoice and registration lines, and numbers outside Pos Malaysia's ranges.
2. **Looks the postcode up** in `data/postcodes.csv`: 67 postcodes, each with the most
   common town printed after it in the 438 **dev** address labels (test labels are
   never used). Rare spellings that are slips of a commoner one ("SHAN ALAM", "PETA ING
   JAYA") are merged first. This repairs towns OCR garbled and expands short forms
   (PJ → Petaling Jaya).
3. **Falls back to the state** from the postcode's first two digits (40–48 Selangor,
   50–60 Kuala Lumpur, 79–86 Johor, …) when no town is known.

The location field lists the table's town first, then the places found in the text.
Postcodes belong to the rules layer, so the spaCy-only variant doesn't use them.

Held-out **test** split, rules variant, location (company, date and total are unchanged):

| Text source | Precision | Recall | **F1 before → after** | Macro F1 before → after |
|---|---|---|---|---|
| Dataset text, 188 | 1.000 → 1.000 | 0.771 → 0.973 | 0.871 → **0.987** | 0.942 → **0.973** |
| Tesseract, 188 | 1.000 → 0.983 | 0.707 → 0.936 | 0.829 → **0.959** | 0.751 → **0.785** |
| EasyOCR, first 40 | 1.000 → 1.000 | 0.750 → 0.975 | 0.857 → **0.987** | 0.722 → **0.761** |

(The macro F1 "after" column also includes the receipt-474 scoring fix described under
[Results](#results-f1).)

Hybrid improves the same way (dataset text 0.788 → 0.987): with a rule-found place on
almost every receipt, spaCy's guesses are no longer used.

Which part helps (test, rules, location F1):

| Text source | Before | + town after postcode | + postcode table |
|---|---|---|---|
| Dataset text | 0.871 | **0.987** | **0.987** |
| Tesseract | 0.829 | 0.921 | **0.959** |

- **On clean text, the printed town alone does it**: the table adds nothing.
- **On OCR text, the table matters**: Tesseract garbles town names ("SHAN ALAM",
  "PETA ING JAYA"), but the postcode digits usually survive, and the table turns them
  back into the right town (precision 0.944 → 0.983, recall 0.899 → 0.936).

- **Caveat: SROIE repeats shops.** 177 of the 183 test postcodes also occur in the dev
  addresses, so the table covers this test set far better than it would new receipts.
  Part 1 (reading the printed town) and part 3 (state ranges) need no table at all; a
  full Pos Malaysia postcode list would replace the dev-built table in a real system.
- **The metric is strict about spelling**: location counts as right only if a predicted
  place appears in the labelled address. "Kuala Lumpur" for an address printed "52000
  KL" counts as wrong, which is why the printed town is kept beside the table's.
- Rebuild the table with `python scripts/build_postcodes.py`.

### Merchant-name correction

Company names are the field OCR damages most, but usually only by a character or two
(near-match recall ~0.8 while exact F1 is ~0.5 with Tesseract). `dms/merchants.py`
replaces a merchant name with the closest known merchant when the two are at least
90 % similar.

- **Known merchants:** the company labels of the 438 **dev** receipts (192 spellings),
  never test labels. 5 rare spellings that were typos of a commoner one ("GARDENIA
  BAKERIES (KI ) SDN BHD" once beside 45 × "(KL)") are merged, leaving 187 merchants in
  `data/merchants.txt`. In the app, merchant names the user corrects are added too, so
  one correction fixes later receipts from the same shop.
- **Threshold, chosen on dev** (each receipt's own label left out of the list while it
  is scored, rules NER, company accuracy):

  | Threshold | Tesseract: accuracy | fixed / broken | Dataset text: accuracy | fixed / broken |
  |---|---|---|---|---|
  | no correction | 0.521 | – | **0.925** | – |
  | 80 | **0.669** | 72 / 7 | 0.900 | 2 / 13 |
  | 85 | 0.653 | 60 / 2 | 0.916 | 2 / 6 |
  | **90 (used)** | 0.639 | 53 / 1 | **0.925** | 2 / 2 |
  | 95 | 0.575 | 25 / 1 | **0.925** | 2 / 2 |

  Below 90, clean names start being "corrected" into *different* merchants with similar
  names (COSWAY (M) SDN BHD vs ECOSWAY.COM SDN BHD; YONG SOON FATT vs Y SOON FATT), so
  90 is the lowest threshold that doesn't hurt the clean dataset text. A name is also
  left alone when two known merchants fit it equally well.

Held-out **test** split, rules variant, scored once:

| Text source | Company F1 before → after | Macro F1 before → after | Names corrected |
|---|---|---|---|
| Tesseract, 188 receipts | 0.489 → **0.586** | 0.785 → **0.809** | 20 (19 right) |
| EasyOCR, first 40 | 0.575 → **0.775** | 0.761 → **0.811** | 9 (9 right) |
| Dataset text, 188 | 0.936 → 0.931 | 0.973 → 0.971 | 2 |

(Macro F1 here includes the postcode step; company F1 doesn't depend on it.)

- **End to end it helps a lot**: +0.10 company F1 with Tesseract, +0.20 with EasyOCR.
- **The ceiling is the list**: only 101 of the 188 test receipts are from a merchant
  in the dev list. A real deployment would grow the list from user corrections, as the
  app does.
- **The one wrong correction is a label problem**: the shop's real name is "GL
  HANDICRAFT & TAILORING"; dev labels spell it "TAII ORING" twice and "TAIL ORING" once,
  so the majority typo was kept, and the test label uses the other one.
- On clean dataset text there is little to fix (2 changes, both near-misses already).
- Runs: `python scripts\evaluate.py --split test --ocr tesseract --merchants`, outputs
  `results\*_merchants*` (the error lists add the name read before correction).

### All four NER models compared

Held-out **test** split, 188 receipts. Macro F1 over company, date and total, the three
fields every model predicts (location and address measure different things, so they are
left out; this is why the rules show 0.968 here and 0.973 in the 4-field table above).

| Model | Company | Date | Total | **Macro F1, dataset text** | **Macro F1, Tesseract text** | Time per receipt (CPU) | Used for search |
|---|---|---|---|---|---|---|---|
| Rules | **0.936** | **0.995** | **0.973** | **0.968** | **0.727** | ~1 ms | yes (sidebar) |
| Hybrid (rules + spaCy) | **0.936** | **0.995** | **0.973** | **0.968** | 0.725 | ~25–40 ms | yes (default) |
| DistilBERT (fine-tuned) | 0.872 | 0.967 | 0.818 | 0.886 | 0.625 | ~0.6–0.8 s | no: 4 of 8 entity types |
| spaCy only | 0.066 | 0.229 | 0.056 | 0.117 | 0.092 | ~70–80 ms | yes (sidebar) |

Field scores are on dataset text. Ranking, the same with both text sources:
rules ≈ hybrid > DistilBERT > spaCy. Training on the receipts lifts a learned model from
0.117 (spaCy, trained on news) to 0.886 (DistilBERT), but ~380 training receipts are not
enough to beat rules written for this domain.

### Findings for the report

- **Domain rules beat a general NER model by a wide margin.** spaCy's
  `en_core_web_sm` is trained on news and web text; on receipts it labels words like
  TEL, JALAN and SUBTOTAL as organisations. Adding it to the rules *lowered*
  location precision (it guesses places when the gazetteer finds none) until the
  postcode step gave the rules a place on almost every receipt.
- **A fine-tuned transformer doesn't beat the rules with ~380 training receipts.**
  DistilBERT reaches 0.886 macro F1 vs the rules' 0.968 on test, but it learns the
  full address, which the rules don't extract. It is not used for search: it finds only
  4 of the system's 8 entity types and is hundreds of times slower.
- **Same score on dev and held-out test (0.942 vs 0.942)** before the postcode step: the
  rules generalise rather than memorise the development receipts.
- **Location was the weakest field on test (recall 0.77)**: test receipts include towns
  missing from the gazetteer. Reading the town after the postcode, plus a postcode →
  town table, lifted it to recall 0.97 (F1 0.871 → 0.987; Tesseract 0.829 → 0.959).
- **End to end, OCR is the bottleneck** (0.959 → 0.795 macro F1 on the same receipts
  with Tesseract). Company names suffer most: they are usually *nearly* right
  (near-match recall ~0.8) but one wrong character fails exact match. Correcting
  names against a list of known merchants (now done: Tesseract company F1 0.489 →
  0.586, see [Merchant-name correction](#merchant-name-correction)), or a stronger OCR
  model (PaddleOCR, or a GPU), would help most.
- **Many remaining "errors" are label or OCR issues**: misspelt labels ("RSTORAN"),
  OCR slips in the provided text ("SDN BND"), and receipts where the label is the
  pre-rounding total while others use the rounded total.

## Project layout

```
app.py                          Streamlit UI (the hosted app)
web_app.py, web/                Thermal, the second (web) UI: JSON API + HTML/CSS/JS page
run_thermal.ps1                 sets up .venv on the first run, then starts Thermal
dms/                            the system (extract, ner, postcodes, fields, merchants, bert_ner,
                                store, similar, pipeline, highlight, results, cli)
scripts/make_samples.py         generates fictional sample receipts into data/samples/
scripts/build_merchants.py      builds data/merchants.txt (known merchants) from SROIE dev labels
scripts/build_postcodes.py      builds data/postcodes.csv (postcode -> town) from SROIE dev labels
scripts/evaluate.py             SROIE evaluation
scripts/tune_tesseract.py       Tesseract settings comparison on dev receipts
scripts/finetune_distilbert.py  fine-tunes DistilBERT on SROIE dev receipts
scripts/evaluate_distilbert.py  DistilBERT vs rules on the test split
scripts/render_report.ps1       renders the report to PDF and page images (needs Word)
tests/test_dms.py               unit + end-to-end tests
tests/test_bert_ner.py          BIO labelling and windowing for DistilBERT
tests/test_evaluate.py          scoring of the SROIE labels (scripts/evaluate.py)
tests/test_merchants.py         merchant-name correction
tests/test_postcodes.py         postcode -> town
tests/test_web_app.py           Thermal's JSON API
tests/test_docs_match_results.py  the scores in this README and the report match results/
conftest.py, pytest.ini         pytest settings (run from the project root)
results/                        evaluation outputs, read by both UIs' Evaluation pages
data/                           in git: samples/, merchants.txt, postcodes.csv; local only: uploads,
                                SROIE, OCR cache and the SQLite database
models/distilbert-sroie/        the fine-tuned model (~255 MB, not in git, made by finetune_distilbert.py)
docs/                           the report (Word, PDF), its Figure 1, the specification and rubric
requirements.txt, packages.txt  Python packages, and the Tesseract package Streamlit Cloud installs
.streamlit/config.toml          Streamlit settings
.claude/launch.json             dev-server configs for Claude Code's preview (Streamlit and Thermal)
.githooks/pre-push              runs the tests before each push (git config core.hooksPath .githooks)
AGENTS.md                       notes for coding agents working in this repo
```

When zipping the source code for submission, leave out `.venv/`, `data/sroie/` and
`data/sroie_cache/` (large, and downloadable), but keep `data/merchants.txt` and `data/postcodes.csv`. `models/distilbert-sroie/` is ~255 MB:
include it only if the submission allows the size; otherwise the app runs without it
(the DistilBERT toggle is greyed out) and it can be rebuilt with
`python scripts\finetune_distilbert.py` (~1 h on CPU).

## Next steps / extra-effort ideas

- [x] Compare OCR engines end to end (EasyOCR vs Tesseract). PaddleOCR not tried yet.
- [x] Merchant-name correction against known merchants (fuzzy match to a merchant list).
- [x] Postcode → town gazetteer for better location recall (built from dev labels; a full
  Pos Malaysia list would cover towns SROIE doesn't have).
- [x] Fine-tune a transformer NER model on SROIE (DistilBERT), compare with the rules.
- [ ] Layout-aware model (LayoutLM) using the OCR box positions.
- [ ] Draw the OCR bounding boxes on the receipt image for highlighted entities.
- [ ] Geographic "similar location" (nearest city by coordinates) instead of text embeddings.
- [ ] Scale test: ingest all 626 SROIE receipts and time search.
