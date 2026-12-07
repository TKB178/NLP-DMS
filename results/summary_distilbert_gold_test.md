# DistilBERT vs rules - gold text, test split, 188 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.936 | 0.936 | 0.936 |
| rules | date | 0.995 | 0.995 | 0.995 |
| rules | total | 0.973 | 0.973 | 0.973 |
| rules | location | 1.000 | 0.973 | 0.987 |
| **rules** | **macro F1 (company, date, total)** | | | **0.968** |
| distilbert | company | 0.876 | 0.867 | 0.872 |
| distilbert | date | 0.989 | 0.947 | 0.967 |
| distilbert | total | 0.914 | 0.739 | 0.818 |
| distilbert | address | 0.963 | 0.957 | 0.960 |
| **distilbert** | **macro F1 (company, date, total)** | | | **0.886** |

| Variant | Company near-match recall (>=90% similar) | ms / receipt |
|---|---|---|
| rules | 0.952 | 1.5 |
| distilbert | 0.888 | 591.5 |
