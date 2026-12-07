# DistilBERT vs rules - tesseract text, test split, 188 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.495 | 0.484 | 0.489 |
| rules | date | 0.888 | 0.803 | 0.844 |
| rules | total | 0.854 | 0.840 | 0.847 |
| rules | location | 0.983 | 0.936 | 0.959 |
| **rules** | **macro F1 (company, date, total)** | | | **0.727** |
| distilbert | company | 0.421 | 0.410 | 0.415 |
| distilbert | date | 0.879 | 0.734 | 0.800 |
| distilbert | total | 0.856 | 0.537 | 0.660 |
| distilbert | address | 0.806 | 0.798 | 0.802 |
| **distilbert** | **macro F1 (company, date, total)** | | | **0.625** |

| Variant | Company near-match recall (>=90% similar) | ms / receipt |
|---|---|---|
| rules | 0.809 | 1.6 |
| distilbert | 0.745 | 622.4 |
