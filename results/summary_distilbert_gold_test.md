# DistilBERT vs rules - gold text, test split, 188 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.936 | 0.936 | 0.936 |
| rules | date | 0.995 | 0.995 | 0.995 |
| rules | total | 0.968 | 0.968 | 0.968 |
| rules | location | 1.000 | 0.771 | 0.871 |
| **rules** | **macro F1 (company, date, total)** | | | **0.966** |
| distilbert | company | 0.876 | 0.867 | 0.872 |
| distilbert | date | 0.989 | 0.947 | 0.967 |
| distilbert | total | 0.908 | 0.734 | 0.812 |
| distilbert | address | 0.963 | 0.957 | 0.960 |
| **distilbert** | **macro F1 (company, date, total)** | | | **0.884** |

| Variant | Company near-match recall (>=90% similar) | ms / receipt |
|---|---|---|
| rules | 0.952 | 1.2 |
| distilbert | 0.888 | 817.3 |
