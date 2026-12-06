# SROIE evaluation — easyocr_test_40 text, 40 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.575 | 0.575 | 0.575 |
| rules | date | 0.941 | 0.800 | 0.865 |
| rules | total | 0.605 | 0.575 | 0.590 |
| rules | location | 1.000 | 0.975 | 0.987 |
| **rules** | **macro F1** | | | **0.754** |
| model | company | 0.028 | 0.025 | 0.026 |
| model | date | 0.294 | 0.125 | 0.175 |
| model | total | 0.500 | 0.100 | 0.167 |
| model | location | 0.200 | 0.050 | 0.080 |
| **model** | **macro F1** | | | **0.112** |
| hybrid | company | 0.575 | 0.575 | 0.575 |
| hybrid | date | 0.914 | 0.800 | 0.853 |
| hybrid | total | 0.605 | 0.575 | 0.590 |
| hybrid | location | 1.000 | 0.975 | 0.987 |
| **hybrid** | **macro F1** | | | **0.751** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.800 | 1.6 |
| model | 0.075 | 217.9 |
| hybrid | 0.800 | 25.5 |

Text extraction: 0.0 s / receipt this run (near 0 when the OCR text came from the cache).
