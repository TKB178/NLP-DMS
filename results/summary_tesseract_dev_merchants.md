# SROIE evaluation — tesseract_dev_merchants text, 438 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.691 | 0.639 | 0.664 |
| rules | date | 0.881 | 0.763 | 0.818 |
| rules | total | 0.704 | 0.675 | 0.689 |
| rules | location | 0.990 | 0.899 | 0.942 |
| **rules** | **macro F1** | | | **0.778** |
| model | company | 0.062 | 0.055 | 0.058 |
| model | date | 0.500 | 0.162 | 0.245 |
| model | total | 0.403 | 0.071 | 0.121 |
| model | location | 0.714 | 0.336 | 0.457 |
| **model** | **macro F1** | | | **0.220** |
| hybrid | company | 0.656 | 0.639 | 0.647 |
| hybrid | date | 0.869 | 0.769 | 0.816 |
| hybrid | total | 0.704 | 0.675 | 0.689 |
| hybrid | location | 0.970 | 0.902 | 0.935 |
| **hybrid** | **macro F1** | | | **0.772** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.703 | 1.5 |
| model | 0.062 | 41.6 |
| hybrid | 0.703 | 25.6 |

Company names replaced by a known merchant: rules 54, model 11, hybrid 54 (of 438 receipts).

Text extraction: 0.0 s / receipt this run (near 0 when the OCR text came from the cache).
