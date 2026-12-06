# SROIE evaluation — gold_test_40 text, 40 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.900 | 0.900 | 0.900 |
| rules | date | 1.000 | 1.000 | 1.000 |
| rules | total | 0.925 | 0.925 | 0.925 |
| rules | location | 1.000 | 0.975 | 0.987 |
| **rules** | **macro F1** | | | **0.953** |
| model | company | 0.156 | 0.125 | 0.139 |
| model | date | 0.412 | 0.175 | 0.246 |
| model | total | 0.500 | 0.100 | 0.167 |
| model | location | 0.037 | 0.025 | 0.030 |
| **model** | **macro F1** | | | **0.145** |
| hybrid | company | 0.900 | 0.900 | 0.900 |
| hybrid | date | 1.000 | 1.000 | 1.000 |
| hybrid | total | 0.925 | 0.925 | 0.925 |
| hybrid | location | 1.000 | 0.975 | 0.987 |
| **hybrid** | **macro F1** | | | **0.953** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.900 | 1.4 |
| model | 0.150 | 206.7 |
| hybrid | 0.900 | 23.7 |
