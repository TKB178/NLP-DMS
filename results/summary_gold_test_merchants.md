# SROIE evaluation — gold_test_merchants text, 188 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.931 | 0.931 | 0.931 |
| rules | date | 0.995 | 0.995 | 0.995 |
| rules | total | 0.973 | 0.973 | 0.973 |
| rules | location | 1.000 | 0.973 | 0.987 |
| **rules** | **macro F1** | | | **0.971** |
| model | company | 0.110 | 0.101 | 0.105 |
| model | date | 0.405 | 0.160 | 0.229 |
| model | total | 0.240 | 0.032 | 0.056 |
| model | location | 0.125 | 0.064 | 0.085 |
| **model** | **macro F1** | | | **0.119** |
| hybrid | company | 0.931 | 0.931 | 0.931 |
| hybrid | date | 0.995 | 0.995 | 0.995 |
| hybrid | total | 0.973 | 0.973 | 0.973 |
| hybrid | location | 1.000 | 0.973 | 0.987 |
| **hybrid** | **macro F1** | | | **0.971** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.952 | 1.7 |
| model | 0.106 | 70.9 |
| hybrid | 0.952 | 31.8 |

Company names replaced by a known merchant: rules 2, model 9, hybrid 2 (of 188 receipts).
