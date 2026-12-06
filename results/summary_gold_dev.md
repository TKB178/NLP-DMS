# SROIE evaluation — gold_dev text, 438 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.935 | 0.925 | 0.930 |
| rules | date | 0.993 | 0.959 | 0.976 |
| rules | total | 0.906 | 0.906 | 0.906 |
| rules | location | 0.988 | 0.952 | 0.970 |
| **rules** | **macro F1** | | | **0.945** |
| model | company | 0.112 | 0.103 | 0.107 |
| model | date | 0.593 | 0.196 | 0.295 |
| model | total | 0.554 | 0.071 | 0.126 |
| model | location | 0.524 | 0.222 | 0.312 |
| **model** | **macro F1** | | | **0.210** |
| hybrid | company | 0.931 | 0.925 | 0.928 |
| hybrid | date | 0.988 | 0.968 | 0.978 |
| hybrid | total | 0.906 | 0.906 | 0.906 |
| hybrid | location | 0.986 | 0.952 | 0.969 |
| **hybrid** | **macro F1** | | | **0.945** |

| Variant | Company near-match recall (≥90% similar) | ms / receipt (NER + fields) |
|---|---|---|
| rules | 0.945 | 2.3 |
| model | 0.158 | 79.3 |
| hybrid | 0.945 | 48.7 |
