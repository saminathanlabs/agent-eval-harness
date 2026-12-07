# Labels

Reference labels for the 120-item blind labeling sample described in [docs/LABELING.md](../docs/LABELING.md).

| File | Contents |
|---|---|
| `model-reference-labels.csv` | One row per item: the pass or fail label and confidence from each of two separate models, the reference label where they agree, and the status of each item |
| `model-reference-agreement.json` | Output of `agent-eval label import` for the 119 items where the two models agree, compared with the harness verdict |

These are **model labels, not human labels**. They do not validate the in-domain judge against people, and the one item where the models disagree (`L0016`) needs a human label. The `passes_bar` value in `model-reference-agreement.json` compares the harness with these model labels only, so it does not meet AC-05, which needs at least 100 human labels. A person who wants to label the sample independently should label the sheet before opening these files.
