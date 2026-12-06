# SROIE evaluation — tesseract_test text, 188 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.495 | 0.484 | 0.489 |
| rules | date | 0.888 | 0.803 | 0.844 |
| rules | total | 0.849 | 0.835 | 0.842 |
| rules | location | 0.983 | 0.936 | 0.959 |
| **rules** | **macro F1** | | | **0.783** |
| model | company | 0.030 | 0.027 | 0.028 |
| model | date | 0.328 | 0.117 | 0.173 |
| model | total | 0.308 | 0.043 | 0.075 |
| model | location | 0.577 | 0.218 | 0.317 |
| **model** | **macro F1** | | | **0.148** |
| hybrid | company | 0.487 | 0.484 | 0.485 |
| hybrid | date | 0.888 | 0.803 | 0.844 |
| hybrid | total | 0.849 | 0.835 | 0.842 |
| hybrid | location | 0.972 | 0.936 | 0.954 |
| **hybrid** | **macro F1** | | | **0.781** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.809 | 1.5 |
| model | 0.048 | 61.7 |
| hybrid | 0.809 | 24.1 |

Text extraction: 0.0 s / receipt this run (near 0 when the OCR text came from the cache).
