# Labels

Reference labels for the 120-item blind labeling sample described in [docs/LABELING.md](../docs/LABELING.md).

| File | Contents |
|---|---|
| `model-reference-labels.csv` | One row per item: the pass or fail label and confidence from each of two separate models, the reference label (the shared label where they agree, or the owner's label from human review where they disagree), and the status of each item |
| `model-reference-agreement.json` | Output of `agent-eval label import` for all 120 reference labels, compared with the harness verdict |

These are **model-generated reference labels with human review of the disagreement**, not a set of human labels. The two models disagree on one item (`L0016`). The owner reviewed it and labeled it fail, for two reasons: the duplicate `Elevation` argument is harmful, and the agent also did not answer properly, since its final answer was only "Done." The other 119 labels come from the models alone, so they do not validate the in-domain judge against people. The `passes_bar` value in `model-reference-agreement.json` compares the harness with these reference labels, so it does not meet AC-05, which needs at least 100 human labels. A person who wants to label the sample independently should label the sheet before opening these files.
