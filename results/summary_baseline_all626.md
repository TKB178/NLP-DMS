# SROIE evaluation — gold text, 626 receipts

| Variant | Field | Precision | Recall | F1 |
|---|---|---|---|---|
| rules | company | 0.667 | 0.482 | 0.560 |
| rules | date | 0.993 | 0.970 | 0.981 |
| rules | total | 0.704 | 0.704 | 0.704 |
| rules | location | 1.000 | 0.886 | 0.940 |
| **rules** | **macro F1** | | | **0.796** |
| model | company | 0.099 | 0.091 | 0.095 |
| model | date | 0.530 | 0.185 | 0.275 |
| model | total | 0.452 | 0.061 | 0.107 |
| model | location | 0.388 | 0.174 | 0.241 |
| **model** | **macro F1** | | | **0.179** |
| hybrid | company | 0.521 | 0.508 | 0.515 |
| hybrid | date | 0.951 | 0.938 | 0.944 |
| hybrid | total | 0.704 | 0.704 | 0.704 |
| hybrid | location | 0.939 | 0.886 | 0.912 |
| **hybrid** | **macro F1** | | | **0.769** |

| Variant | ms / receipt (NER + field selection) |
|---|---|
| rules | 0.8 |
| model | 34.1 |
| hybrid | 22.2 |
