"""Judge-versus-human agreement: Cohen's kappa with a bootstrap interval.

Used two ways:

1. Validation on public human labels. PandaLM's test set (WeOpenML/PandaLM,
   Apache-2.0) has 999 pairwise comparisons, each labelled by three people,
   plus the verdicts of two automatic judges (GPT-3.5 and PandaLM-7B). Labels
   are three-way: 0 tie, 1 response 1 is better, 2 response 2 is better.
2. In-domain calibration. ``label sample`` exports attempts for a person to
   label pass or fail; ``label import`` reads the labels back and compares
   them with the judge or checker verdicts.

Kappa is undefined when expected agreement is 1 (both raters use one label);
it is reported as ``None`` then, never as 0 or 1.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from agent_eval_harness.stats import percentile
from agent_eval_harness.types import JSON

PASS_THRESHOLD = 0.6
MIN_ITEMS = 100


@dataclass(frozen=True)
class KappaResult:
    kappa: float | None
    observed: float
    expected: float
    n: int
    low: float | None = None
    high: float | None = None
    positive_agreement: float | None = None
    negative_agreement: float | None = None

    @property
    def label(self) -> str:
        return landis_koch(self.kappa)

    def to_dict(self) -> JSON:
        return {
            "kappa": self.kappa,
            "observed": self.observed,
            "expected": self.expected,
            "n": self.n,
            "low": self.low,
            "high": self.high,
            "positive_agreement": self.positive_agreement,
            "negative_agreement": self.negative_agreement,
            "label": self.label,
        }


def landis_koch(kappa: float | None) -> str:
    """Verbal label from Landis and Koch (1977)."""
    if kappa is None:
        return "undefined"
    if kappa < 0:
        return "poor"
    for bound, name in (
        (0.20, "slight"),
        (0.40, "fair"),
        (0.60, "moderate"),
        (0.80, "substantial"),
    ):
        if kappa <= bound:
            return name
    return "almost perfect"


def _kappa_parts(a: Sequence[Any], b: Sequence[Any]) -> tuple[float | None, float, float]:
    n = len(a)
    if n == 0 or n != len(b):
        raise ValueError("rater sequences must be non-empty and of equal length")
    observed = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / (n * n)
    if expected >= 1.0:
        return None, observed, expected
    return (observed - expected) / (1.0 - expected), observed, expected


def cohen_kappa(
    a: Sequence[Any], b: Sequence[Any], resamples: int = 2000, seed: int = 0, positive: Any = None
) -> KappaResult:
    """Cohen's kappa with a percentile bootstrap over items.

    With ``positive`` set (binary labels), positive and negative specific
    agreement are reported beside kappa.
    """
    kappa, observed, expected = _kappa_parts(a, b)
    n = len(a)
    rng = random.Random(seed)  # noqa: S311 - statistical resampling, not security
    draws = []
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        k, _, _ = _kappa_parts([a[i] for i in idx], [b[i] for i in idx])
        if k is not None:
            draws.append(k)
    low = percentile(draws, 2.5) if draws else None
    high = percentile(draws, 97.5) if draws else None
    pos = neg = None
    if positive is not None:
        both_pos = sum(1 for x, y in zip(a, b, strict=True) if positive in (x, y) and x == y)
        both_neg = sum(1 for x, y in zip(a, b, strict=True) if positive not in (x, y))
        a_pos, b_pos = sum(1 for x in a if x == positive), sum(1 for y in b if y == positive)
        pos = 2 * both_pos / (a_pos + b_pos) if a_pos + b_pos else None
        neg_total = (n - a_pos) + (n - b_pos)
        neg = 2 * both_neg / neg_total if neg_total else None
    return KappaResult(
        kappa=kappa,
        observed=observed,
        expected=expected,
        n=n,
        low=low,
        high=high,
        positive_agreement=pos,
        negative_agreement=neg,
    )


# PandaLM --------------------------------------------------------------------------

PANDALM_SOURCE = (
    "WeOpenML/PandaLM @ 3871806e72b4832f815ecafd24d3503c73403f48, data/testset-v1.json, "
    "data/gpt-3.5-turbo-testset-v1.json, data/pandalm-7b-testset-v1.json (Apache-2.0)"
)
# GPT-3.5's verdicts are strings; "Tie" is 0 and "garbage" (no usable verdict) is
# kept as its own label, so it always counts as a disagreement.
_GPT_MAP = {"0": 0, "1": 1, "2": 2, "Tie": 0}


def pandalm_label_rows(testset: list[JSON], gpt: list[JSON], pandalm: list[JSON]) -> list[JSON]:
    """Join the three PandaLM files into one row per item (labels only, no text)."""
    by_gpt = {int(r["idx"]): r for r in gpt}
    by_pl = {int(r["idx"]): r for r in pandalm}
    rows = []
    for item in testset:
        idx = int(item["idx"])
        g = str(by_gpt[idx]["gpt_result"])
        rows.append(
            {
                "idx": idx,
                "cmp_key": str(item.get("cmp_key", "")),
                "motivation_app": str(item.get("motivation_app", "")),
                "annotators": [
                    int(item["annotator1"]),
                    int(item["annotator2"]),
                    int(item["annotator3"]),
                ],
                "gpt35": _GPT_MAP.get(g, "invalid"),
                "pandalm7b": int(by_pl[idx]["pandalm_result"]),
            }
        )
    return rows


def majority(labels: Sequence[int]) -> int | None:
    value, count = Counter(labels).most_common(1)[0]
    return value if count * 2 > len(labels) else None


def pandalm_agreement(rows: list[JSON], resamples: int = 2000) -> JSON:
    """Inter-annotator kappas and each judge against the human majority."""
    pairs = {}
    for i, j in ((0, 1), (0, 2), (1, 2)):
        a = [r["annotators"][i] for r in rows]
        b = [r["annotators"][j] for r in rows]
        pairs[f"annotator{i + 1}_vs_annotator{j + 1}"] = cohen_kappa(
            a, b, resamples=resamples, seed=10 + i * 3 + j
        ).to_dict()
    with_majority = [(r, majority(r["annotators"])) for r in rows]
    kept = [(r, m) for r, m in with_majority if m is not None]
    human = [m for _, m in kept]
    judges = {}
    for key, name in (("gpt35", "GPT-3.5 (gpt-3.5-turbo)"), ("pandalm7b", "PandaLM-7B")):
        verdicts = [r[key] for r, _ in kept]
        result = cohen_kappa(human, verdicts, resamples=resamples, seed=hash_seed(key))
        judges[key] = {
            "name": name,
            **result.to_dict(),
            "invalid_verdicts": sum(1 for v in verdicts if v == "invalid"),
            "passes_bar": bool(
                result.kappa is not None
                and result.kappa >= PASS_THRESHOLD
                and result.n >= MIN_ITEMS
            ),
        }
    return {
        "source": PANDALM_SOURCE,
        "items": len(rows),
        "items_with_majority": len(kept),
        "items_without_majority": len(rows) - len(kept),
        "labels": {"0": "tie", "1": "response 1 better", "2": "response 2 better"},
        "inter_annotator": pairs,
        "judges": judges,
        "threshold": PASS_THRESHOLD,
        "min_items": MIN_ITEMS,
    }


def hash_seed(text: str) -> int:
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:4], "big")


# In-domain labelling workflow ----------------------------------------------------------

# The sheet a person labels is blind: it has no machine verdict and no config name.
# The verdicts live in a separate key file that ``import_labels`` joins on item_id.
LABEL_FIELDS = ["item_id", "task_id", "prompt", "final_answer", "actions", "human_label", "notes"]
# Longest "actions" cell; longer text is cut and marked so the labeller knows.
ACTIONS_LIMIT = 2000


def summarize_actions(trace: JSON) -> str:
    """What the agent did, for the labeller: its tool calls, then its state changes.

    Function-calling and write tasks are graded on what the agent did, not on its
    final text, so the sheet needs this column. Call ids and tool results are left
    out: they can hint at the provider or at the grader's verdict.
    """
    parts = []
    for event in trace.get("events", []):
        if event.get("type") == "tool_call":
            args = json.dumps(event.get("arguments"), sort_keys=True, ensure_ascii=False)
            parts.append(f"{event.get('name')}({args})")
    for change in trace.get("changes", []):
        parts.append("changed " + json.dumps(change, sort_keys=True, ensure_ascii=False))
    text = "; ".join(parts)
    return text if len(text) <= ACTIONS_LIMIT else text[:ACTIONS_LIMIT] + " [cut]"


def sample_for_labeling(
    results: list[JSON],
    traces: dict[tuple[str, str, str, int], JSON],
    tasks: dict[str, JSON],
    size: int = 120,
    seed: int = 7,
) -> list[JSON]:
    """A stratified sample (half machine passes, half fails) for human labelling.

    Each row carries the machine verdict for the key file; ``rows_to_csv`` leaves
    it (and the config name) out of the sheet so the labeller works blind.
    """
    graded = [r for r in results if r["outcome"] in {"pass", "fail"}]
    rng = random.Random(seed)  # noqa: S311 - sampling, not security
    passes = [r for r in graded if r["outcome"] == "pass"]
    fails = [r for r in graded if r["outcome"] == "fail"]
    rng.shuffle(passes)
    rng.shuffle(fails)
    half = size // 2
    # Fill a short stratum from the other one, in both directions, so the sheet
    # reaches ``size`` items whenever the run has that many graded attempts.
    n_pass = min(len(passes), max(half, size - len(fails)))
    chosen = passes[:n_pass] + fails[: size - n_pass]
    rows = []
    for number, r in enumerate(
        sorted(chosen, key=lambda x: (x["task_id"], x["config"], x["attempt"])), start=1
    ):
        trace = traces.get((r["suite"], r["task_id"], r["config"], r["attempt"]), {})
        rows.append(
            {
                "item_id": f"L{number:04d}",
                "suite": r["suite"],
                "task_id": r["task_id"],
                "config": r["config"],
                "attempt": r["attempt"],
                "prompt": tasks.get(r["task_id"], {}).get("prompt", ""),
                "final_answer": trace.get("final_answer") or "",
                "actions": summarize_actions(trace),
                "machine_verdict": r["outcome"],
                "human_label": "",
                "notes": "",
            }
        )
    return rows


def rows_to_csv(rows: list[JSON]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=LABEL_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _csv_safe(row.get(k, "")) for k in LABEL_FIELDS})
    return out.getvalue()


def _csv_safe(value: Any) -> str:
    """Neutralize spreadsheet formulas in untrusted text (CSV injection)."""
    text = str(value)
    return "'" + text if text[:1] in {"=", "+", "-", "@", "\t", "\r"} else text


def label_key(rows: list[JSON]) -> JSON:
    """The machine verdicts for a label sheet, kept apart from the sheet itself."""
    return {
        "schema_version": 1,
        "kind": "label_key",
        "items": {
            r["item_id"]: {
                "suite": r["suite"],
                "task_id": r["task_id"],
                "config": r["config"],
                "attempt": r["attempt"],
                "machine_verdict": r["machine_verdict"],
            }
            for r in rows
        },
    }


def import_labels(csv_text: str, key: JSON) -> JSON:
    """Join a labelled sheet with its key and measure agreement (kappa, pass is positive)."""
    if key.get("kind") != "label_key":
        raise ValueError("not a label key file")
    reader = csv.DictReader(io.StringIO(csv_text))
    missing = set(LABEL_FIELDS) - set(reader.fieldnames or [])
    if missing:
        raise ValueError(f"label sheet is missing columns {sorted(missing)}")
    human, machine, skipped, unknown = [], [], 0, 0
    for row in reader:
        # A short row leaves its missing cells as None; read them as empty.
        label = (row["human_label"] or "").strip().lower()
        item = key["items"].get((row["item_id"] or "").strip())
        if item is None:
            unknown += 1
            continue
        if label not in {"pass", "fail"}:
            skipped += 1
            continue
        human.append(label)
        machine.append(str(item["machine_verdict"]).strip().lower())
    base = {
        "skipped": skipped,
        "unknown_items": unknown,
        "threshold": PASS_THRESHOLD,
        "min_items": MIN_ITEMS,
    }
    if not human:
        return {"n": 0, "kappa": None, "label": "undefined", "passes_bar": False, **base}
    result = cohen_kappa(human, machine, positive="pass")
    return {
        **result.to_dict(),
        **base,
        "passes_bar": bool(
            result.kappa is not None and result.kappa >= PASS_THRESHOLD and result.n >= MIN_ITEMS
        ),
    }
