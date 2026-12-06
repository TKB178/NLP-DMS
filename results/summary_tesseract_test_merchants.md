# SROIE evaluation — tesseract_test_merchants text, 188 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.592 | 0.580 | 0.586 |
| rules | date | 0.888 | 0.803 | 0.844 |
| rules | total | 0.849 | 0.835 | 0.842 |
| rules | location | 0.983 | 0.936 | 0.959 |
| **rules** | **macro F1** | | | **0.808** |
| model | company | 0.042 | 0.037 | 0.040 |
| model | date | 0.328 | 0.117 | 0.173 |
| model | total | 0.308 | 0.043 | 0.075 |
| model | location | 0.577 | 0.218 | 0.317 |
| **model** | **macro F1** | | | **0.151** |
| hybrid | company | 0.583 | 0.580 | 0.581 |
| hybrid | date | 0.888 | 0.803 | 0.844 |
| hybrid | total | 0.849 | 0.835 | 0.842 |
| hybrid | location | 0.972 | 0.936 | 0.954 |
| **hybrid** | **macro F1** | | | **0.805** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.809 | 2.6 |
| model | 0.048 | 130.1 |
| hybrid | 0.809 | 58.5 |

Company names replaced by a known merchant: rules 20, model 4, hybrid 20 (of 188 receipts).

Text extraction: 0.0 s / receipt this run (near 0 when the OCR text came from the cache).
