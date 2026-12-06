# SROIE evaluation — tesseract_dev text, 438 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.563 | 0.521 | 0.541 |
| rules | date | 0.881 | 0.763 | 0.818 |
| rules | total | 0.704 | 0.675 | 0.689 |
| rules | location | 0.990 | 0.899 | 0.942 |
| **rules** | **macro F1** | | | **0.748** |
| model | company | 0.041 | 0.037 | 0.039 |
| model | date | 0.500 | 0.162 | 0.245 |
| model | total | 0.403 | 0.071 | 0.121 |
| model | location | 0.714 | 0.336 | 0.457 |
| **model** | **macro F1** | | | **0.215** |
| hybrid | company | 0.534 | 0.521 | 0.527 |
| hybrid | date | 0.869 | 0.769 | 0.816 |
| hybrid | total | 0.704 | 0.675 | 0.689 |
| hybrid | location | 0.970 | 0.902 | 0.935 |
| **hybrid** | **macro F1** | | | **0.742** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.703 | 1.5 |
| model | 0.062 | 59.4 |
| hybrid | 0.703 | 27.0 |

Text extraction: 0.0 s / receipt this run (near 0 when the OCR text came from the cache).
