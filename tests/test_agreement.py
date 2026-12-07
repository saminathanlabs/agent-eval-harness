"""Judge agreement: Cohen's kappa, the PandaLM reference numbers and the blind label workflow."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Collection
from typing import Any

import pytest

from agent_eval_harness.agreement import (
    LABEL_FIELDS,
    MIN_ITEMS,
    PANDALM_SOURCE,
    PASS_THRESHOLD,
    KappaResult,
    _csv_safe,
    cohen_kappa,
    hash_seed,
    import_labels,
    label_key,
    landis_koch,
    majority,
    pandalm_agreement,
    pandalm_label_rows,
    rows_to_csv,
    sample_for_labeling,
    summarize_actions,
)
from agent_eval_harness.suites import read_data_bytes

# Cohen's kappa -----------------------------------------------------------------------------


def _table(both_yes: int, a_only: int, b_only: int, both_no: int) -> tuple[list[str], list[str]]:
    """Two raters' labels from a 2x2 table (rows: rater A, columns: rater B)."""
    a = ["y"] * both_yes + ["y"] * a_only + ["n"] * b_only + ["n"] * both_no
    b = ["y"] * both_yes + ["n"] * a_only + ["y"] * b_only + ["n"] * both_no
    return a, b


def test_perfect_agreement_is_one() -> None:
    result = cohen_kappa([0, 1, 2, 1, 0, 2], [0, 1, 2, 1, 0, 2], resamples=200)
    assert result.kappa == 1.0 and result.observed == 1.0
    assert result.expected == pytest.approx(1 / 3)
    assert result.low == 1.0 and result.high == 1.0
    assert result.label == "almost perfect"


def test_chance_agreement_is_zero() -> None:
    result = cohen_kappa([1, 1, 0, 0], [1, 0, 1, 0], resamples=100)
    assert result.observed == 0.5 and result.expected == 0.5
    assert result.kappa == 0.0 and result.label == "slight"


def test_worked_2x2_example() -> None:
    # 50 items: both yes 20, A yes B no 5, A no B yes 10, both no 15.
    # p_o = 35/50 = 0.7, p_e = (25*30 + 25*20) / 2500 = 0.5, kappa = 0.2 / 0.5 = 0.4.
    a, b = _table(20, 5, 10, 15)
    result = cohen_kappa(a, b, resamples=300, positive="y")
    assert result.n == 50
    assert result.observed == pytest.approx(0.7)
    assert result.expected == pytest.approx(0.5)
    assert result.kappa == pytest.approx(0.4)
    assert result.label == "fair"
    assert result.positive_agreement == pytest.approx(40 / 55)
    assert result.negative_agreement == pytest.approx(30 / 45)
    assert result.low is not None and result.high is not None
    assert result.low < 0.4 < result.high


def test_worse_than_chance_is_negative() -> None:
    result = cohen_kappa([1, 0, 1, 0], [0, 1, 0, 1], resamples=50)
    assert result.kappa == -1.0 and result.label == "poor"


def test_kappa_is_undefined_when_both_raters_use_one_label() -> None:
    result = cohen_kappa(["pass"] * 5, ["pass"] * 5, resamples=50, positive="pass")
    assert result.kappa is None and result.label == "undefined"
    assert result.observed == 1.0 and result.expected == 1.0
    assert result.low is None and result.high is None
    assert result.positive_agreement == 1.0 and result.negative_agreement is None
    none_positive = cohen_kappa(["fail"] * 3, ["fail"] * 3, resamples=10, positive="pass")
    assert none_positive.positive_agreement is None and none_positive.negative_agreement == 1.0


def test_kappa_bootstrap_is_seeded() -> None:
    a, b = _table(20, 5, 10, 15)
    one = cohen_kappa(a, b, resamples=200, seed=4)
    assert one == cohen_kappa(a, b, resamples=200, seed=4)


@pytest.mark.parametrize(("a", "b"), [([], []), ([1, 2], [1]), ([1], [1, 2])])
def test_kappa_needs_equal_non_empty_sequences(a: list[int], b: list[int]) -> None:
    with pytest.raises(ValueError, match="non-empty and of equal length"):
        cohen_kappa(a, b)


def test_kappa_result_to_dict() -> None:
    result = KappaResult(kappa=0.5, observed=0.75, expected=0.5, n=8)
    assert result.to_dict() == {
        "kappa": 0.5,
        "observed": 0.75,
        "expected": 0.5,
        "n": 8,
        "low": None,
        "high": None,
        "positive_agreement": None,
        "negative_agreement": None,
        "label": "moderate",
    }


@pytest.mark.parametrize(
    ("kappa", "label"),
    [
        (None, "undefined"),
        (-0.01, "poor"),
        (0.0, "slight"),
        (0.2, "slight"),
        (0.21, "fair"),
        (0.4, "fair"),
        (0.41, "moderate"),
        (0.6, "moderate"),
        (0.61, "substantial"),
        (0.8, "substantial"),
        (0.81, "almost perfect"),
        (1.0, "almost perfect"),
    ],
)
def test_landis_koch(kappa: float | None, label: str) -> None:
    assert landis_koch(kappa) == label


# PandaLM -----------------------------------------------------------------------------------


def test_majority() -> None:
    assert majority([1, 1, 2]) == 1
    assert majority([2, 2, 2]) == 2
    assert majority([0, 1, 2]) is None
    assert majority([1, 2]) is None


def test_hash_seed_is_stable_and_32_bit() -> None:
    assert hash_seed("gpt35") == hash_seed("gpt35")
    assert hash_seed("gpt35") != hash_seed("pandalm7b")
    assert 0 <= hash_seed("x") < 2**32


def test_pandalm_label_rows_join_the_three_files() -> None:
    testset = [
        {
            "idx": i,
            "cmp_key": "a_b",
            "motivation_app": "App",
            "annotator1": 1,
            "annotator2": 1,
            "annotator3": 2,
            "instruction": "never copied",
        }
        for i in range(5)
    ]
    gpt = [{"idx": i, "gpt_result": v} for i, v in enumerate(["0", "1", "2", "Tie", "garbage"])]
    pandalm = [{"idx": i, "pandalm_result": i % 3} for i in reversed(range(5))]
    rows = pandalm_label_rows(testset, gpt, pandalm)
    assert [r["gpt35"] for r in rows] == [0, 1, 2, 0, "invalid"]
    assert [r["pandalm7b"] for r in rows] == [0, 1, 2, 0, 1]
    assert rows[0] == {
        "idx": 0,
        "cmp_key": "a_b",
        "motivation_app": "App",
        "annotators": [1, 1, 2],
        "gpt35": 0,
        "pandalm7b": 0,
    }
    assert all("instruction" not in r for r in rows)


def test_pandalm_agreement_on_a_small_table() -> None:
    rows = [
        {"annotators": [1, 1, 1], "gpt35": 1, "pandalm7b": 1},
        {"annotators": [2, 2, 1], "gpt35": 2, "pandalm7b": 1},
        {"annotators": [0, 1, 2], "gpt35": 0, "pandalm7b": 0},
        {"annotators": [0, 0, 0], "gpt35": "invalid", "pandalm7b": 0},
    ]
    out = pandalm_agreement(rows, resamples=50)
    assert out["items"] == 4 and out["items_with_majority"] == 3
    assert out["items_without_majority"] == 1
    assert set(out["inter_annotator"]) == {
        "annotator1_vs_annotator2",
        "annotator1_vs_annotator3",
        "annotator2_vs_annotator3",
    }
    # Annotators 1 and 2: labels (1, 2, 0, 0) and (1, 2, 1, 0); p_o = 3/4, p_e = 5/16.
    assert out["inter_annotator"]["annotator1_vs_annotator2"]["kappa"] == pytest.approx(7 / 11)
    gpt = out["judges"]["gpt35"]
    assert gpt["n"] == 3 and gpt["invalid_verdicts"] == 1 and gpt["passes_bar"] is False
    assert gpt["observed"] == pytest.approx(2 / 3)
    assert out["judges"]["pandalm7b"]["name"] == "PandaLM-7B"
    assert out["threshold"] == PASS_THRESHOLD and out["min_items"] == MIN_ITEMS


def test_pandalm_reference_numbers_from_the_bundled_labels() -> None:
    labels = [
        json.loads(line)
        for line in read_data_bytes("pandalm/labels.jsonl").decode("utf-8").splitlines()
        if line
    ]
    out = pandalm_agreement(labels, resamples=100)
    assert out["source"] == PANDALM_SOURCE
    assert out["items"] == 999
    pairs = out["inter_annotator"]
    assert round(pairs["annotator1_vs_annotator2"]["kappa"], 3) == 0.852
    assert round(pairs["annotator1_vs_annotator3"]["kappa"], 3) == 0.879
    assert round(pairs["annotator2_vs_annotator3"]["kappa"], 3) == 0.862
    gpt, pl = out["judges"]["gpt35"], out["judges"]["pandalm7b"]
    assert round(gpt["kappa"], 3) == 0.476 and round(pl["kappa"], 3) == 0.435
    assert gpt["invalid_verdicts"] > 0 and pl["invalid_verdicts"] == 0
    assert gpt["passes_bar"] is False and pl["passes_bar"] is False
    for v in [*pairs.values(), gpt, pl]:
        assert v["low"] <= v["kappa"] <= v["high"]


# The blind label workflow ------------------------------------------------------------------

SECRET_CONFIGS = ("zebra-config-alpha", "zebra-config-beta")


def _graded(n_pass: int, n_fail: int, n_excluded: int = 0) -> list[dict[str, Any]]:
    outcomes = ["pass"] * n_pass + ["fail"] * n_fail + ["excluded"] * n_excluded
    return [
        {
            "suite": "ops",
            "task_id": f"task-{i // 4:03d}",
            "config": SECRET_CONFIGS[i % 2],
            "attempt": i % 4 + 1,
            "outcome": o,
        }
        for i, o in enumerate(outcomes)
    ]


def _traces(results: list[dict[str, Any]]) -> dict[tuple[str, str, str, int], dict[str, Any]]:
    return {
        (r["suite"], r["task_id"], r["config"], r["attempt"]): {
            "final_answer": f"answer {r['task_id']}"
        }
        for r in results
    }


def _tasks(results: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {r["task_id"]: {"prompt": f"prompt for {r['task_id']}"} for r in results}


def _sample(
    n_pass: int, n_fail: int, size: int, n_excluded: int = 0, seed: int = 7
) -> list[dict[str, Any]]:
    results = _graded(n_pass, n_fail, n_excluded)
    return sample_for_labeling(results, _traces(results), _tasks(results), size=size, seed=seed)


def test_sample_is_stratified_by_machine_verdict() -> None:
    rows = _sample(40, 40, size=20, n_excluded=10)
    verdicts = [r["machine_verdict"] for r in rows]
    assert verdicts.count("pass") == 10 and verdicts.count("fail") == 10
    assert [r["item_id"] for r in rows] == [f"L{i:04d}" for i in range(1, 21)]
    keys = [(r["task_id"], r["config"], r["attempt"]) for r in rows]
    assert keys == sorted(keys)
    first = rows[0]
    assert first["prompt"] == f"prompt for {first['task_id']}"
    assert first["final_answer"] == f"answer {first['task_id']}"
    assert first["human_label"] == "" and first["notes"] == ""
    assert rows == _sample(40, 40, size=20, n_excluded=10)  # seeded
    assert rows != _sample(40, 40, size=20, n_excluded=10, seed=8)


@pytest.mark.parametrize(
    ("n_pass", "n_fail", "size", "want_pass", "want_fail"),
    [
        (40, 40, 21, 10, 11),
        (5, 100, 20, 5, 15),  # few passes: fails fill the sheet
        (100, 5, 20, 15, 5),  # few fails: passes fill the sheet
        (200, 10, 120, 110, 10),
        (6, 4, 20, 6, 4),  # fewer graded attempts than the size: take them all
        (0, 30, 10, 0, 10),
    ],
)
def test_sample_fills_a_short_stratum_from_the_other(
    n_pass: int, n_fail: int, size: int, want_pass: int, want_fail: int
) -> None:
    verdicts = [r["machine_verdict"] for r in _sample(n_pass, n_fail, size)]
    assert (verdicts.count("pass"), verdicts.count("fail")) == (want_pass, want_fail)


def test_sample_tolerates_missing_traces_and_tasks() -> None:
    rows = sample_for_labeling(_graded(2, 2), {}, {}, size=4)
    assert len(rows) == 4
    assert all(r["prompt"] == "" and r["final_answer"] == "" and r["actions"] == "" for r in rows)


def test_actions_show_calls_and_changes_but_no_ids_or_results() -> None:
    trace = {
        "events": [
            {"type": "model", "text": None},
            {
                "type": "tool_call",
                "id": "fx_secret_1",
                "name": "get_order",
                "arguments": {"order_id": "O-1008"},
            },
            {"type": "tool_result", "id": "fx_secret_1", "content": {"status": "shipped"}},
            {
                "type": "tool_call",
                "id": "fx_secret_2",
                "name": "cancel_order",
                "arguments": {"reason": "café", "order_id": "O-1008"},
            },
        ],
        "changes": [{"op": "cancel_order", "order_id": "O-1008"}],
    }
    text = summarize_actions(trace)
    assert text == (
        'get_order({"order_id": "O-1008"}); '
        'cancel_order({"order_id": "O-1008", "reason": "café"}); '
        'changed {"op": "cancel_order", "order_id": "O-1008"}'
    )
    assert "fx_secret" not in text and "shipped" not in text
    assert summarize_actions({}) == ""


def test_long_actions_are_cut_and_marked() -> None:
    trace = {"events": [{"type": "tool_call", "name": "browse", "arguments": {"url": "x" * 5000}}]}
    text = summarize_actions(trace)
    assert len(text) == 2000 + len(" [cut]") and text.endswith(" [cut]")


def test_the_actions_cell_is_csv_safe() -> None:
    row = {
        "item_id": "L0001",
        "task_id": "t",
        "prompt": "p",
        "final_answer": "a",
        "actions": "=HYPERLINK(1)",
        "human_label": "",
        "notes": "",
    }
    parsed = next(csv.DictReader(io.StringIO(rows_to_csv([row]))))
    assert parsed["actions"] == "'=HYPERLINK(1)"


def test_the_sheet_is_blind_and_the_key_holds_the_verdicts() -> None:
    rows = _sample(30, 30, size=20)
    sheet = rows_to_csv(rows)
    parsed = list(csv.DictReader(io.StringIO(sheet)))
    assert list(parsed[0]) == LABEL_FIELDS
    for hidden in ("machine_verdict", "config", "suite", "attempt", *SECRET_CONFIGS):
        assert hidden not in sheet
    assert {r["human_label"] for r in parsed} == {""}
    key = label_key(rows)
    assert key["kind"] == "label_key" and key["schema_version"] == 1
    assert set(key["items"]) == {r["item_id"] for r in parsed}
    item = key["items"]["L0001"]
    assert set(item) == {"suite", "task_id", "config", "attempt", "machine_verdict"}
    assert item["config"] in SECRET_CONFIGS and item["suite"] == "ops"
    assert item["machine_verdict"] in {"pass", "fail"}


@pytest.mark.parametrize(
    "text", ["=1+1", "+1", "-1", "@SUM(A1)", "\tcmd", "\rcmd", '=HYPERLINK("http://x")']
)
def test_formula_cells_get_a_leading_quote(text: str) -> None:
    assert _csv_safe(text) == "'" + text


@pytest.mark.parametrize("value", ["a=1", " =1", "1-2", "", "'quoted", "plain text", 42])
def test_other_cells_are_unchanged(value: Any) -> None:
    assert _csv_safe(value) == str(value)


def test_numbers_that_start_with_a_sign_are_escaped() -> None:
    assert _csv_safe(-5) == "'-5"


def test_formula_escaping_in_the_sheet() -> None:
    row = {
        "item_id": "L0001",
        "task_id": "t",
        "prompt": "@cmd|' /C calc'!A0",
        "final_answer": '=HYPERLINK("http://evil","x")',
        "human_label": "",
        "notes": "-2+3",
    }
    parsed = next(csv.DictReader(io.StringIO(rows_to_csv([row]))))
    assert parsed["prompt"] == "'@cmd|' /C calc'!A0"
    assert parsed["final_answer"] == '\'=HYPERLINK("http://evil","x")'
    assert parsed["notes"] == "'-2+3"
    assert parsed["item_id"] == "L0001"


# import_labels -----------------------------------------------------------------------------


def _key(verdicts: list[str]) -> dict[str, Any]:
    rows = [
        {
            "item_id": f"L{i:04d}",
            "suite": "ops",
            "task_id": f"t{i}",
            "config": "c",
            "attempt": 1,
            "machine_verdict": v,
        }
        for i, v in enumerate(verdicts, start=1)
    ]
    return label_key(rows)


def _sheet(labels: dict[str, str], fields: list[str] | None = None) -> str:
    fields = fields or LABEL_FIELDS
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for item_id, label in labels.items():
        writer.writerow(
            {
                "item_id": item_id,
                "task_id": "t",
                "prompt": "p",
                "final_answer": "a",
                "human_label": label,
                "notes": "",
            }
        )
    return out.getvalue()


def _agreeing(machine: list[str], disagree: Collection[int] = ()) -> dict[str, str]:
    flip = {"pass": "fail", "fail": "pass"}
    return {f"L{i:04d}": (flip[v] if i in disagree else v) for i, v in enumerate(machine, start=1)}


def test_import_labels_rejects_a_wrong_key() -> None:
    for key in ({"kind": "baseline", "items": {}}, {}):
        with pytest.raises(ValueError, match="not a label key file"):
            import_labels(_sheet({}), key)


def test_import_labels_rejects_missing_columns() -> None:
    sheet = _sheet({"L0001": "pass"}, fields=["item_id", "task_id", "human_label"])
    want = r"missing columns \['actions', 'final_answer', 'notes', 'prompt'\]"
    with pytest.raises(ValueError, match=want):
        import_labels(sheet, _key(["pass"]))
    with pytest.raises(ValueError, match="missing columns"):
        import_labels("", _key(["pass"]))


def test_import_labels_counts_skipped_and_unknown_items() -> None:
    machine = ["pass", "fail", "pass", "fail", "pass", "fail"]
    labels = {
        "L0001": "pass",
        "L0002": " FAIL ",
        "L0003": "Pass",
        "L0004": "fail",
        "L0005": "",
        "L0006": "unsure",
        "L9999": "pass",
        " L0001 ": "pass",
    }
    result = import_labels(_sheet(labels), _key(machine))
    assert result["skipped"] == 2
    assert result["unknown_items"] == 1
    assert result["n"] == 5  # the padded item id still matches L0001
    assert result["kappa"] == 1.0
    assert result["passes_bar"] is False  # fewer than 100 items
    assert result["threshold"] == PASS_THRESHOLD and result["min_items"] == MIN_ITEMS


def test_import_labels_reads_a_short_row_as_unlabelled() -> None:
    # A hand-edited sheet can lose trailing cells; csv fills them with None.
    sheet = _sheet({"L0001": "pass"}) + "L0002\n"
    result = import_labels(sheet, _key(["pass", "fail"]))
    assert result["n"] == 1 and result["skipped"] == 1 and result["unknown_items"] == 0


def test_import_labels_with_no_usable_labels() -> None:
    result = import_labels(_sheet({"L0001": "", "L0002": "?", "X": "pass"}), _key(["pass", "fail"]))
    assert result == {
        "n": 0,
        "kappa": None,
        "label": "undefined",
        "passes_bar": False,
        "skipped": 2,
        "unknown_items": 1,
        "threshold": PASS_THRESHOLD,
        "min_items": MIN_ITEMS,
    }


def test_the_bar_needs_kappa_0_6_on_100_items() -> None:
    machine = ["pass", "fail"] * 50
    perfect = import_labels(_sheet(_agreeing(machine)), _key(machine))
    assert perfect["n"] == 100 and perfect["kappa"] == 1.0 and perfect["passes_bar"] is True
    assert perfect["positive_agreement"] == 1.0 and perfect["negative_agreement"] == 1.0
    # 99 items: same agreement, too few items.
    short = import_labels(_sheet(_agreeing(machine[:99])), _key(machine[:99]))
    assert short["kappa"] == 1.0 and short["passes_bar"] is False
    # 20 disagreements in 100 balanced items: p_o = 0.8, p_e = 0.5, kappa = 0.6.
    at_bar = import_labels(_sheet(_agreeing(machine, set(range(1, 21)))), _key(machine))
    assert at_bar["kappa"] == pytest.approx(0.6) and at_bar["passes_bar"] is True
    # 22 disagreements: kappa 0.56, below the bar.
    below = import_labels(_sheet(_agreeing(machine, set(range(1, 23)))), _key(machine))
    assert below["kappa"] == pytest.approx(0.56) and below["passes_bar"] is False
    assert below["label"] == "moderate"


def test_import_labels_with_one_label_everywhere_is_undefined() -> None:
    machine = ["pass"] * 120
    result = import_labels(_sheet(_agreeing(machine)), _key(machine))
    assert result["kappa"] is None and result["label"] == "undefined"
    assert result["passes_bar"] is False


def test_sample_then_import_round_trip() -> None:
    rows = _sample(70, 70, size=120)
    key = label_key(rows)
    parsed = list(csv.DictReader(io.StringIO(rows_to_csv(rows))))
    labels = {r["item_id"]: key["items"][r["item_id"]]["machine_verdict"] for r in parsed}
    result = import_labels(_sheet(labels), json.loads(json.dumps(key)))
    assert result["n"] == 120 and result["kappa"] == 1.0 and result["passes_bar"] is True
