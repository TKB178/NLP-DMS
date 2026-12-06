# SROIE evaluation — easyocr_test_40_merchants text, 40 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.775 | 0.775 | 0.775 |
| rules | date | 0.941 | 0.800 | 0.865 |
| rules | total | 0.605 | 0.575 | 0.590 |
| rules | location | 1.000 | 0.975 | 0.987 |
| **rules** | **macro F1** | | | **0.804** |
| model | company | 0.083 | 0.075 | 0.079 |
| model | date | 0.294 | 0.125 | 0.175 |
| model | total | 0.500 | 0.100 | 0.167 |
| model | location | 0.200 | 0.050 | 0.080 |
| **model** | **macro F1** | | | **0.125** |
| hybrid | company | 0.775 | 0.775 | 0.775 |
| hybrid | date | 0.914 | 0.800 | 0.853 |
| hybrid | total | 0.605 | 0.575 | 0.590 |
| hybrid | location | 1.000 | 0.975 | 0.987 |
| **hybrid** | **macro F1** | | | **0.801** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.800 | 1.5 |
| model | 0.075 | 203.3 |
| hybrid | 0.800 | 23.9 |

Company names replaced by a known merchant: rules 9, model 2, hybrid 9 (of 40 receipts).

Text extraction: 0.0 s / receipt this run (near 0 when the OCR text came from the cache).
