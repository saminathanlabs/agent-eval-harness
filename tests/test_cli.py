"""The agent-eval command line, driven through main() with no network and no spend."""

from __future__ import annotations

import csv
import io
import json
import socket
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_eval_harness.cli import build_parser, main

REPO = Path(__file__).resolve().parents[1]
CONFIGS = REPO / "configs"


def _refuse(*_args: Any, **_kwargs: Any) -> None:
    raise RuntimeError("network access is disabled in tests")


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """The fixture run, a no-op candidate and a planted regression, made once per module."""
    root = tmp_path_factory.mktemp("cli-runs")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(socket.socket, "connect", _refuse)
        mp.setattr(socket, "create_connection", _refuse)
        mp.delenv("ANTHROPIC_API_KEY", raising=False)
        mp.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
        for name in ("fixtures", "gate-noop", "gate-regressed"):
            code = main(
                ["run", str(CONFIGS / f"{name}.yaml"), "--output", str(root / name), "--quiet"]
            )
            assert code == 0
        assert (
            main(
                [
                    "baseline",
                    str(root / "fixtures"),
                    "--config",
                    "reliable",
                    "--out",
                    str(root / "baseline.json"),
                ]
            )
            == 0
        )
    yield root


# suites ------------------------------------------------------------------------------------


def test_suites_list(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["suites", "list"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [line.split(":")[0] for line in out] == ["ops", "bfcl"]
    assert out[0].startswith("ops: 36 tasks (") and out[1].startswith("bfcl: 40 tasks (")
    assert all(" sha256 " in line for line in out)


def test_suites_verify(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["suites", "verify"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out and all(line.startswith("ok  ") for line in out)


# run ---------------------------------------------------------------------------------------


def _small_config(tmp_path: Path, **extra: Any) -> Path:
    lines = [
        "schema_version: 1",
        "name: small",
        "suites: [ops]",
        "attempts: 1",
        f"output_dir: {tmp_path / 'from-config'}",
        "agents:",
        "  - {name: oracle, provider: oracle}",
    ]
    lines += [f"{k}: {v}" for k, v in extra.items()]
    path = tmp_path / "small.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_run_writes_outputs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "run"
    assert main(["run", str(_small_config(tmp_path)), "--output", str(out)]) == 0
    err = capsys.readouterr().err
    assert "36/36 attempts" in err and f"wrote {out} (36 attempts" in err
    assert "spend 0.0 USD" in err
    for name in ("manifest.json", "results.jsonl", "traces.jsonl"):
        assert (out / name).is_file()
    results = [json.loads(x) for x in (out / "results.jsonl").read_text("utf-8").splitlines()]
    assert len(results) == 36 and {r["outcome"] for r in results} == {"pass"}
    assert not (tmp_path / "from-config").exists()


def test_run_uses_the_config_output_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", str(_small_config(tmp_path)), "--quiet"]) == 0
    assert (tmp_path / "from-config" / "results.jsonl").is_file()
    assert "/36 attempts" not in capsys.readouterr().err


# report ------------------------------------------------------------------------------------


def test_report(runs: Path, tmp_path: Path) -> None:
    assert (
        main(
            [
                "report",
                str(runs / "fixtures"),
                "--no-reference",
                "--resamples",
                "100",
                "--out",
                str(tmp_path),
            ]
        )
        == 0
    )
    report = json.loads((tmp_path / "report.json").read_text("utf-8"))
    assert report["schema_version"] == 1
    assert set(report["configs"]) == {"reliable", "brittle", "gullible"}
    assert (tmp_path / "report.md").read_text("utf-8").strip()


def test_report_with_simulation(runs: Path, tmp_path: Path) -> None:
    sim = tmp_path / "sim.json"
    assert main(["simulate", "--out", str(sim), "--reps", "30", "--harness-runs", "2"]) == 0
    assert (
        main(
            [
                "report",
                str(runs / "fixtures"),
                "--no-reference",
                "--resamples",
                "100",
                "--simulation",
                str(sim),
                "--out",
                str(tmp_path / "r"),
            ]
        )
        == 0
    )
    assert (tmp_path / "r" / "report.json").is_file()


def test_report_on_missing_run_is_exit_2(tmp_path: Path) -> None:
    assert main(["report", str(tmp_path / "nothing"), "--no-reference"]) == 2


# simulate ----------------------------------------------------------------------------------


def test_simulate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "deep" / "sim.json"
    assert main(["simulate", "--out", str(out), "--reps", "30", "--harness-runs", "2"]) == 0
    data = json.loads(out.read_text("utf-8"))
    assert isinstance(data, dict) and data
    assert f"wrote {out}" in capsys.readouterr().err


# baseline and gate -------------------------------------------------------------------------


def test_baseline(runs: Path) -> None:
    baseline = json.loads((runs / "baseline.json").read_text("utf-8"))
    assert isinstance(baseline, dict)
    assert "reliable" in json.dumps(baseline)


def test_gate_passes_a_no_op_change(
    runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    summary = tmp_path / "summary.md"
    decision = tmp_path / "decision.json"
    code = main(
        [
            "gate",
            "--baseline",
            str(runs / "baseline.json"),
            "--run-dir",
            str(runs / "gate-noop"),
            "--config",
            "candidate",
            "--summary",
            str(summary),
            "--decision-out",
            str(decision),
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "Gate passed" in out
    assert summary.read_text("utf-8") in out
    assert json.loads(decision.read_text("utf-8"))["exit_code"] == 0


def test_gate_blocks_a_planted_regression(
    runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    decision = tmp_path / "decision.json"
    code = main(
        [
            "gate",
            "--baseline",
            str(runs / "baseline.json"),
            "--run-dir",
            str(runs / "gate-regressed"),
            "--config",
            "candidate",
            "--decision-out",
            str(decision),
        ]
    )
    assert code == 1
    assert "Gate blocked" in capsys.readouterr().out
    saved = json.loads(decision.read_text("utf-8"))
    assert saved["exit_code"] == 1 and {"ops", "bfcl"} <= set(saved["suites"])


def test_gate_summary_appends(runs: Path, tmp_path: Path) -> None:
    summary = tmp_path / "summary.md"
    summary.write_text("before\n", encoding="utf-8")
    argv = [
        "gate",
        "--baseline",
        str(runs / "baseline.json"),
        "--run-dir",
        str(runs / "gate-noop"),
        "--config",
        "candidate",
        "--summary",
        str(summary),
    ]
    assert main(argv) == 0
    assert summary.read_text("utf-8").startswith("before\n## Gate passed")


def test_gate_bad_inputs_are_exit_2(
    runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    def gate(baseline: Path, run_dir: Path) -> int:
        return main(
            [
                "gate",
                "--baseline",
                str(baseline),
                "--run-dir",
                str(run_dir),
                "--config",
                "candidate",
            ]
        )

    assert gate(tmp_path / "missing.json", runs / "gate-noop") == 2
    assert "gate input error" in capsys.readouterr().err
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert gate(bad, runs / "gate-noop") == 2
    empty_run = tmp_path / "empty-run"
    empty_run.mkdir()
    (empty_run / "manifest.json").write_text(
        (runs / "gate-noop" / "manifest.json").read_text("utf-8"), encoding="utf-8"
    )
    assert gate(runs / "baseline.json", empty_run) == 2
    assert "results.jsonl" in capsys.readouterr().err


def test_gate_refuses_a_changed_suite(runs: Path, tmp_path: Path) -> None:
    tampered = tmp_path / "tampered"
    tampered.mkdir()
    manifest = json.loads((runs / "gate-noop" / "manifest.json").read_text("utf-8"))
    manifest["suites"]["ops"]["sha256"] = "0" * 64
    (tampered / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tampered / "results.jsonl").write_text(
        (runs / "gate-noop" / "results.jsonl").read_text("utf-8"), encoding="utf-8"
    )
    assert (
        main(
            [
                "gate",
                "--baseline",
                str(runs / "baseline.json"),
                "--run-dir",
                str(tampered),
                "--config",
                "candidate",
            ]
        )
        == 2
    )


def test_gate_with_an_unknown_candidate_is_not_a_pass(runs: Path) -> None:
    code = main(
        [
            "gate",
            "--baseline",
            str(runs / "baseline.json"),
            "--run-dir",
            str(runs / "gate-noop"),
            "--config",
            "nobody",
        ]
    )
    assert code != 0


# label -------------------------------------------------------------------------------------


def test_label_sample_then_import(
    runs: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "labels"
    assert (
        main(
            [
                "label",
                "sample",
                str(runs / "fixtures"),
                "--out",
                str(out),
                "--size",
                "40",
                "--seed",
                "3",
            ]
        )
        == 0
    )
    sheet = (out / "label-sheet.csv").read_text("utf-8")
    key = json.loads((out / "label-key.json").read_text("utf-8"))
    rows = list(csv.DictReader(io.StringIO(sheet)))
    assert len(rows) == 40 and key["kind"] == "label_key" and len(key["items"]) == 40
    # The sheet is blind: no machine verdict and no config name.
    assert "machine_verdict" not in sheet and "config" not in rows[0]
    for name in ("reliable", "brittle", "gullible"):
        assert f",{name}," not in sheet
    verdicts = {item["machine_verdict"] for item in key["items"].values()}
    assert verdicts == {"pass", "fail"}

    for row in rows:  # a labeller who agrees with the machine on every item
        row["human_label"] = key["items"][row["item_id"]]["machine_verdict"]
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    labelled = tmp_path / "labelled.csv"
    labelled.write_text(buffer.getvalue(), encoding="utf-8")
    capsys.readouterr()
    result_path = tmp_path / "agreement.json"
    assert (
        main(
            [
                "label",
                "import",
                str(labelled),
                "--key",
                str(out / "label-key.json"),
                "--out",
                str(result_path),
            ]
        )
        == 0
    )
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(result_path.read_text("utf-8"))
    assert printed["n"] == 40 and printed["kappa"] == pytest.approx(1.0)
    assert printed["passes_bar"] is False  # fewer items than the minimum


def test_label_import_with_a_wrong_key_is_exit_2(tmp_path: Path) -> None:
    sheet = tmp_path / "sheet.csv"
    sheet.write_text("item_id,human_label\n", encoding="utf-8")
    key = tmp_path / "key.json"
    key.write_text(json.dumps({"kind": "something else"}), encoding="utf-8")
    assert main(["label", "import", str(sheet), "--key", str(key)]) == 2


# dashboard ---------------------------------------------------------------------------------


def test_dashboard(runs: Path, tmp_path: Path) -> None:
    assert (
        main(
            [
                "report",
                str(runs / "fixtures"),
                "--no-reference",
                "--resamples",
                "100",
                "--out",
                str(tmp_path),
            ]
        )
        == 0
    )
    decision = tmp_path / "decision.json"
    main(
        [
            "gate",
            "--baseline",
            str(runs / "baseline.json"),
            "--run-dir",
            str(runs / "gate-regressed"),
            "--config",
            "candidate",
            "--decision-out",
            str(decision),
        ]
    )
    out = tmp_path / "site" / "dashboard.html"
    assert (
        main(
            [
                "dashboard",
                "--report",
                str(tmp_path / "report.json"),
                "--gate",
                f"planted regression={decision}",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    html = out.read_text("utf-8")
    assert html.startswith("<!doctype html>") and "planted regression" in html


def test_dashboard_bad_inputs_are_exit_2(runs: Path, tmp_path: Path) -> None:
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    out = str(tmp_path / "d.html")
    assert (
        main(["dashboard", "--report", str(report), "--gate", "no-equals-sign", "--out", out]) == 2
    )
    assert main(["dashboard", "--report", str(report), "--gate", "=file", "--out", out]) == 2
    decision = tmp_path / "not-a-decision.json"
    decision.write_text(json.dumps({"verdict": "pass"}), encoding="utf-8")
    assert (
        main(["dashboard", "--report", str(report), "--gate", f"g={decision}", "--out", out]) == 2
    )
    old = tmp_path / "old.json"
    old.write_text(json.dumps({"schema_version": 0}), encoding="utf-8")
    assert main(["dashboard", "--report", str(old), "--out", out]) == 2
    assert main(["dashboard", "--report", str(tmp_path / "missing.json"), "--out", out]) == 2
    assert not Path(out).exists()


# reference analyses ------------------------------------------------------------------------


@pytest.mark.parametrize("command", ["taubench", "agreement"])
def test_reference_commands(
    command: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([command, "--resamples", "30"]) == 0
    printed = json.loads(capsys.readouterr().out)
    out = tmp_path / f"{command}.json"
    assert main([command, "--resamples", "30", "--out", str(out)]) == 0
    assert json.loads(out.read_text("utf-8")) == printed


# errors ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "agents: [\n",  # not YAML
        "- just\n- a list\n",  # not a mapping
        "schema_version: 1\nname: x\nagents: []\n",  # no agents
        "schema_version: 1\nname: x\nsurprise: 1\nagents:\n  - {name: o, provider: oracle}\n",
        "schema_version: 1\nname: x\nattempts: lots\nagents:\n  - {name: o, provider: oracle}\n",
    ],
)
def test_bad_config_is_exit_2(
    text: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text(text, encoding="utf-8")
    assert main(["run", str(path), "--output", str(tmp_path / "out")]) == 2
    assert capsys.readouterr().err.startswith("error: ")
    assert not (tmp_path / "out").exists()


def test_missing_config_is_exit_2(tmp_path: Path) -> None:
    assert main(["run", str(tmp_path / "nope.yaml")]) == 2


def test_paid_config_without_opt_in_is_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "live"
    assert main(["run", str(CONFIGS / "live-anthropic.yaml"), "--output", str(out)]) == 2
    assert "error: " in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize(
    "argv",
    [
        ["frobnicate"],
        [],
        ["suites"],
        ["suites", "delete"],
        ["gate", "--baseline", "b.json"],
        ["label"],
        ["simulate", "--reps", "many", "--out", "x"],
    ],
)
def test_usage_errors_exit_2(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(argv)
    assert info.value.code == 2
    assert "usage: agent-eval" in capsys.readouterr().err


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["--version"])
    assert info.value.code == 0
    assert capsys.readouterr().out.startswith("agent-eval ")


def test_every_command_has_help() -> None:
    parser = build_parser()
    help_text = parser.format_help()
    for command in (
        "suites",
        "run",
        "report",
        "simulate",
        "baseline",
        "gate",
        "dashboard",
        "taubench",
        "agreement",
        "label",
        "demo",
    ):
        assert command in help_text


# demo --------------------------------------------------------------------------------------


@pytest.mark.slow
def test_demo(tmp_path: Path) -> None:
    out = tmp_path / "demo"
    assert main(["demo", "--out", str(out), "--configs", str(CONFIGS), "--reps", "30"]) == 0
    html = (out / "dashboard.html").read_text("utf-8")
    assert "no-op change, new seed" in html and "planted 10-point regression" in html
    assert json.loads((out / "gate-noop.decision.json").read_text("utf-8"))["exit_code"] == 0
    assert json.loads((out / "gate-regressed.decision.json").read_text("utf-8"))["exit_code"] == 1
    for name in ("fixtures/report.json", "fixtures/report.md", "simulation.json", "baseline.json"):
        assert (out / name).is_file()


def test_demo_stops_on_a_failed_step(tmp_path: Path) -> None:
    assert (
        main(
            [
                "demo",
                "--out",
                str(tmp_path / "demo"),
                "--configs",
                str(tmp_path / "no-configs"),
                "--reps",
                "30",
            ]
        )
        == 2
    )
    assert not (tmp_path / "demo" / "dashboard.html").exists()
