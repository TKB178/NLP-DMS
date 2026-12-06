# SROIE evaluation — tesseract_test_40 text, 40 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.425 | 0.425 | 0.425 |
| rules | date | 0.917 | 0.825 | 0.868 |
| rules | total | 0.875 | 0.875 | 0.875 |
| rules | location | 1.000 | 0.975 | 0.987 |
| **rules** | **macro F1** | | | **0.789** |
| model | company | 0.030 | 0.025 | 0.027 |
| model | date | 0.385 | 0.125 | 0.189 |
| model | total | 0.600 | 0.150 | 0.240 |
| model | location | 0.312 | 0.125 | 0.179 |
| **model** | **macro F1** | | | **0.159** |
| hybrid | company | 0.425 | 0.425 | 0.425 |
| hybrid | date | 0.917 | 0.825 | 0.868 |
| hybrid | total | 0.875 | 0.875 | 0.875 |
| hybrid | location | 1.000 | 0.975 | 0.987 |
| **hybrid** | **macro F1** | | | **0.789** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.775 | 1.6 |
| model | 0.075 | 226.6 |
| hybrid | 0.775 | 29.0 |

Text extraction: 0.0 s / receipt this run (near 0 when the OCR text came from the cache).
