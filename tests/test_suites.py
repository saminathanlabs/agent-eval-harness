"""Bundled suites: counts, ids, integrity hashes and ``suites verify``."""

from __future__ import annotations

import json

import pytest

from agent_eval_harness import suites as suites_mod
from agent_eval_harness.suites import (
    SUITES,
    SuiteError,
    load_manifest,
    load_suite,
    parse_tasks,
    read_data_bytes,
    sha256_bytes,
    tasks_to_jsonl,
    verify_all,
    verify_file,
)
from agent_eval_harness.suites.bfcl import (
    build_bfcl_tasks,
    gold_arguments,
    restore_name,
    sanitize_name,
    select_subset,
    subset_ids,
)
from agent_eval_harness.suites.ops_build import build_ops_tasks


def test_both_suites_load_with_expected_counts() -> None:
    ops, bfcl = load_suite("ops"), load_suite("bfcl")
    assert len(ops.tasks) == 36
    assert len(bfcl.tasks) == 40
    assert len(ops.tasks) + len(bfcl.tasks) == 76
    assert all(t.suite == "ops" for t in ops.tasks)
    assert all(t.suite == "bfcl" for t in bfcl.tasks)


def test_task_ids_unique_across_suites() -> None:
    ids = [t.id for name in SUITES for t in load_suite(name).tasks]
    assert len(ids) == len(set(ids)) == 76


def test_sha256_is_stable_and_matches_manifest() -> None:
    manifest = load_manifest()
    for name, relative in SUITES.items():
        first, second = load_suite(name), load_suite(name)
        assert first.sha256 == second.sha256
        assert first.sha256 == manifest["files"][relative]["sha256"]
        assert first.sha256 == sha256_bytes(read_data_bytes(relative))
        assert first.tasks == second.tasks


def test_unverified_load_gives_same_hash() -> None:
    assert load_suite("ops", verify=False).sha256 == load_suite("ops").sha256


def test_frozen_ops_file_equals_the_build() -> None:
    assert tasks_to_jsonl(build_ops_tasks()).encode("utf-8") == read_data_bytes("ops/tasks.jsonl")


def test_frozen_bfcl_file_equals_the_build_from_the_subset() -> None:
    subset = [
        json.loads(line)
        for line in read_data_bytes("bfcl/subset.jsonl").decode("utf-8").splitlines()
        if line.strip()
    ]
    assert [s["id"] for s in subset] == subset_ids()
    built = tasks_to_jsonl(build_bfcl_tasks(subset)).encode("utf-8")
    assert built == read_data_bytes("bfcl/tasks.jsonl")


def test_tasks_round_trip_through_jsonl() -> None:
    tasks = load_suite("bfcl").tasks
    assert parse_tasks(tasks_to_jsonl(tasks).encode("utf-8")) == tasks


def test_verify_all_lists_every_manifest_file() -> None:
    digests = verify_all()
    manifest = load_manifest()
    assert set(digests) == set(manifest["files"])
    for rel, digest in digests.items():
        assert digest == manifest["files"][rel]["sha256"]


def test_verify_detects_a_tampered_file(monkeypatch: pytest.MonkeyPatch) -> None:
    real = suites_mod.read_data_bytes

    def tampered(relative: str) -> bytes:
        data = real(relative)
        return data + b"\n" if relative == "ops/tasks.jsonl" else data

    monkeypatch.setattr(suites_mod, "read_data_bytes", tampered)
    with pytest.raises(SuiteError, match="does not match manifest"):
        load_suite("ops")
    with pytest.raises(SuiteError, match="does not match manifest"):
        verify_all()
    # bfcl is untouched and still loads.
    assert len(load_suite("bfcl").tasks) == 40


def test_verify_rejects_unlisted_and_missing_files() -> None:
    with pytest.raises(SuiteError, match="not listed"):
        verify_file("ops/nope.jsonl")
    with pytest.raises(SuiteError, match="missing data file"):
        read_data_bytes("ops/nope.jsonl")


def test_unknown_suite() -> None:
    with pytest.raises(SuiteError, match="unknown suite"):
        load_suite("nope")


def test_task_in_wrong_suite_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(SUITES, "bfcl", "ops/tasks.jsonl")
    with pytest.raises(SuiteError, match="belongs to suite ops"):
        load_suite("bfcl", verify=False)


def test_parse_tasks_errors() -> None:
    row = load_suite("ops").tasks[0].to_dict()
    line = json.dumps(row).encode("utf-8")
    with pytest.raises(SuiteError, match="duplicate task ids"):
        parse_tasks(line + b"\n" + line + b"\n")
    bad = dict(row, surprise=1)
    with pytest.raises(SuiteError, match="line 2"):
        parse_tasks(line + b"\n" + json.dumps(bad).encode("utf-8"))
    missing = {k: v for k, v in row.items() if k != "check"}
    with pytest.raises(SuiteError, match="line 1"):
        parse_tasks(json.dumps(missing).encode("utf-8"))
    assert parse_tasks(b"\n\n" + line + b"\n\n")[0].id == row["id"]


def test_bfcl_helpers() -> None:
    assert sanitize_name("math.factorial") == "math-factorial"
    assert restore_name("math-factorial") == "math.factorial"
    with pytest.raises(ValueError, match="reversible"):
        sanitize_name("a-b")
    ids = subset_ids()
    assert len(ids) == 40 and ids[0] == "simple_python_0" and ids[-1] == "simple_python_390"
    gt = {"n": [5], "mode": ["", "fast"], "base": ["", 10], "nested": [{"k": ["", "v"]}]}
    assert gold_arguments(gt, required=["n"]) == {"n": 5, "nested": {"k": "v"}}
    assert gold_arguments({"mode": ["", "fast"]}, required=["mode"]) == {"mode": "fast"}
    with pytest.raises(ValueError, match="non-empty list"):
        gold_arguments({"n": []}, required=[])


def test_bfcl_select_and_build_errors() -> None:
    q = [
        {
            "id": i,
            "question": [[{"role": "user", "content": "x"}]],
            "function": [{"name": "f", "parameters": {"type": "dict", "properties": {}}}],
        }
        for i in subset_ids()
    ]
    a = [{"id": i, "ground_truth": [{"f": {}}]} for i in subset_ids()]
    subset = select_subset(q, a)
    assert len(subset) == 40
    assert len(build_bfcl_tasks(subset[:1])) == 1
    two = dict(subset[0], function=subset[0]["function"] * 2)
    with pytest.raises(ValueError, match="exactly one"):
        build_bfcl_tasks([two])
    other = dict(subset[0], ground_truth=[{"g": {}}])
    with pytest.raises(ValueError, match="different function"):
        build_bfcl_tasks([other])


def test_bfcl_tasks_use_json_schema_types() -> None:
    for task in load_suite("bfcl").tasks:
        assert task.category == "function_calling"
        assert task.check["type"] == "bfcl"
        assert task.check["function"] == task.tools[0].name
        text = json.dumps(task.tools[0].parameters)
        assert '"dict"' not in text and '"float"' not in text and '"tuple"' not in text
