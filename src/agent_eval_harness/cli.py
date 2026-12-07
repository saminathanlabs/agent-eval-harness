"""``agent-eval`` command line.

Exit codes: 0 success (or gate passed), 1 gate blocked, 2 bad input or config
(including a gate that cannot judge, such as a suite hash mismatch).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from agent_eval_harness import __version__
from agent_eval_harness.types import JSON

EXIT_OK, EXIT_BLOCK, EXIT_INVALID = 0, 1, 2


def _write_json(path: str | Path, data: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    return path


def _say(message: str) -> None:
    print(message, file=sys.stderr)


def _has_key(env: dict[str, str]) -> bool:
    return bool(env.get("ANTHROPIC_API_KEY") or env.get("ANTHROPIC_AUTH_TOKEN"))


def _suite_hashes(run_dir: Path) -> dict[str, str]:
    manifest = json.loads((run_dir / "manifest.json").read_text("utf-8"))
    return {name: info["sha256"] for name, info in manifest["suites"].items()}


# Commands ----------------------------------------------------------------------------------


def cmd_suites(args: argparse.Namespace) -> int:
    from agent_eval_harness.suites import SUITES, load_suite, verify_all  # noqa: PLC0415

    if args.action == "verify":
        for rel, digest in verify_all().items():
            print(f"ok  {digest[:16]}  {rel}")
        return EXIT_OK
    for name in SUITES:
        suite = load_suite(name)
        cats: dict[str, int] = {}
        for task in suite.tasks:
            cats[task.category] = cats.get(task.category, 0) + 1
        detail = ", ".join(f"{k} {v}" for k, v in sorted(cats.items()))
        print(f"{name}: {len(suite.tasks)} tasks ({detail}) sha256 {suite.sha256[:16]}")
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    from agent_eval_harness.config import load_config  # noqa: PLC0415
    from agent_eval_harness.runner import run  # noqa: PLC0415

    env = dict(os.environ)
    if args.output:
        env["AEH_OUTPUT_DIR"] = args.output
    config = load_config(args.config, env)

    def progress(done: int, total: int) -> None:
        if done == total or done % max(1, total // 10) == 0:
            _say(f"  {done}/{total} attempts")

    manifest = run(config, env_has_key=_has_key(env), progress=None if args.quiet else progress)
    _say(
        f"wrote {config.output_dir} ({manifest['jobs']} attempts, "
        f"{manifest['wall_seconds']} s, spend {manifest['spend_usd']} USD)"
    )
    return EXIT_OK


def cmd_report(args: argparse.Namespace) -> int:
    from agent_eval_harness.report import build_report, write_report  # noqa: PLC0415

    simulation = None
    if args.simulation:
        simulation = json.loads(Path(args.simulation).read_text("utf-8"))
    report = build_report(
        args.run_dir,
        resamples=args.resamples,
        reference=not args.no_reference,
        simulation=simulation,
    )
    json_path, md_path = write_report(report, args.out or args.run_dir)
    _say(f"wrote {json_path} and {md_path}")
    return EXIT_OK


def cmd_simulate(args: argparse.Namespace) -> int:
    from agent_eval_harness.simulate import run_all  # noqa: PLC0415

    path = _write_json(args.out, run_all(reps=args.reps, harness_runs=args.harness_runs))
    _say(f"wrote {path}")
    return EXIT_OK


def cmd_baseline(args: argparse.Namespace) -> int:
    from agent_eval_harness.gate import make_baseline  # noqa: PLC0415
    from agent_eval_harness.runner import load_results  # noqa: PLC0415

    run_dir = Path(args.run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text("utf-8"))
    baseline = make_baseline(
        load_results(run_dir / "results.jsonl"), args.config, _suite_hashes(run_dir), manifest
    )
    _say(f"wrote {_write_json(args.out, baseline)}")
    return EXIT_OK


def cmd_gate(args: argparse.Namespace) -> int:
    from agent_eval_harness.gate import (  # noqa: PLC0415
        GateInputError,
        GateOptions,
        evaluate,
        load_json,
        step_summary,
    )
    from agent_eval_harness.runner import load_results  # noqa: PLC0415

    run_dir = Path(args.run_dir)
    try:
        baseline = load_json(args.baseline)
        if not (run_dir / "results.jsonl").is_file():
            raise GateInputError(f"missing file {run_dir / 'results.jsonl'}")
        options = GateOptions(
            tolerance=args.tolerance,
            mode=args.mode,
            max_cost_per_attempt_usd=args.max_cost_per_attempt,
            max_latency_p95_ms=args.max_latency_p95_ms,
        )
        decision = evaluate(
            baseline,
            load_results(run_dir / "results.jsonl"),
            args.config,
            _suite_hashes(run_dir),
            options,
        )
    except GateInputError as exc:
        _say(f"gate input error: {exc}")
        return EXIT_INVALID
    summary = step_summary(decision)
    print(summary)
    if args.summary:
        with Path(args.summary).open("a", encoding="utf-8") as handle:
            handle.write(summary)
    if args.decision_out:
        _write_json(args.decision_out, decision.to_dict())
    return decision.exit_code


def cmd_dashboard(args: argparse.Namespace) -> int:
    from agent_eval_harness.dashboard import build_dashboard  # noqa: PLC0415

    report = json.loads(Path(args.report).read_text("utf-8"))
    gates: dict[str, JSON] = {}
    for item in args.gate or []:
        name, _, path = item.partition("=")
        if not name or not path:
            _say(f"--gate expects NAME=FILE, got {item!r}")
            return EXIT_INVALID
        gates[name] = json.loads(Path(path).read_text("utf-8"))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_dashboard(report, gates), encoding="utf-8")
    _say(f"wrote {out}")
    return EXIT_OK


def cmd_reference(args: argparse.Namespace) -> int:
    from agent_eval_harness.report import reference_analyses  # noqa: PLC0415

    data = reference_analyses(args.resamples)
    part = data["taubench"] if args.command == "taubench" else data["agreement"]
    if args.out:
        _say(f"wrote {_write_json(args.out, part)}")
    else:
        print(json.dumps(part, indent=2, sort_keys=True))
    return EXIT_OK


def cmd_label(args: argparse.Namespace) -> int:
    from agent_eval_harness.agreement import (  # noqa: PLC0415
        import_labels,
        label_key,
        rows_to_csv,
        sample_for_labeling,
    )
    from agent_eval_harness.runner import load_jsonl  # noqa: PLC0415
    from agent_eval_harness.suites import SUITES, load_suite  # noqa: PLC0415

    if args.action == "import":
        key = json.loads(Path(args.key).read_text("utf-8"))
        result = import_labels(Path(args.sheet).read_text("utf-8"), key)
        print(json.dumps(result, indent=2, sort_keys=True))
        if args.out:
            _write_json(args.out, result)
        return EXIT_OK
    run_dir = Path(args.run_dir)
    results = load_jsonl(run_dir / "results.jsonl")
    traces = {
        (t["suite"], t["task_id"], t["config"], t["attempt"]): t
        for t in load_jsonl(run_dir / "traces.jsonl")
    }
    tasks = {t.id: {"prompt": t.prompt} for name in SUITES for t in load_suite(name).tasks}
    rows = sample_for_labeling(results, traces, tasks, size=args.size, seed=args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "label-sheet.csv").write_text(rows_to_csv(rows), encoding="utf-8")
    _write_json(out / "label-key.json", label_key(rows))
    _say(
        f"wrote {out / 'label-sheet.csv'} ({len(rows)} items, blind) and "
        f"{out / 'label-key.json'}; label each row pass or fail, then run "
        "'agent-eval label import'"
    )
    return EXIT_OK


def cmd_demo(args: argparse.Namespace) -> int:
    """The whole offline pipeline, from fixtures to dashboard. No network, no spend."""
    root = Path(args.out)
    configs = Path(args.configs)
    steps: list[tuple[str, list[str]]] = [
        (
            "run fixtures",
            ["run", str(configs / "fixtures.yaml"), "--output", str(root / "fixtures"), "--quiet"],
        ),
        (
            "simulate",
            ["simulate", "--out", str(root / "simulation.json"), "--reps", str(args.reps)],
        ),
        (
            "report",
            ["report", str(root / "fixtures"), "--simulation", str(root / "simulation.json")],
        ),
        (
            "baseline",
            [
                "baseline",
                str(root / "fixtures"),
                "--config",
                "reliable",
                "--out",
                str(root / "baseline.json"),
            ],
        ),
    ]
    for name in ("gate-noop", "gate-regressed"):
        steps.append(
            (
                f"run {name}",
                ["run", str(configs / f"{name}.yaml"), "--output", str(root / name), "--quiet"],
            )
        )
    for step_name, argv in steps:
        _say(f"[demo] {step_name}")
        code = main(argv)
        if code != EXIT_OK:
            return code
    expected = {"gate-noop": EXIT_OK, "gate-regressed": EXIT_BLOCK}
    for name, want in expected.items():
        _say(f"[demo] gate {name}")
        code = main(
            [
                "gate",
                "--baseline",
                str(root / "baseline.json"),
                "--run-dir",
                str(root / name),
                "--config",
                "candidate",
                "--decision-out",
                str(root / f"{name}.decision.json"),
            ]
        )
        if code != want:
            _say(f"[demo] gate {name} returned {code}, expected {want}")
            return EXIT_INVALID
    return main(
        [
            "dashboard",
            "--report",
            str(root / "fixtures" / "report.json"),
            "--gate",
            f"no-op change, new seed={root / 'gate-noop.decision.json'}",
            "--gate",
            f"planted 10-point regression={root / 'gate-regressed.decision.json'}",
            "--out",
            str(root / "dashboard.html"),
        ]
    )


# Parser ------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-eval",
        description=(
            "Evaluate tool-using agents with confidence intervals, a regression gate, "
            "judge agreement checks and a failure taxonomy."
        ),
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("suites", help="list or verify the bundled task suites")
    p.add_argument("action", choices=["list", "verify"])
    p.set_defaults(func=cmd_suites)

    p = sub.add_parser("run", help="run a configuration (YAML)")
    p.add_argument("config")
    p.add_argument("--output", help="output directory (overrides the config)")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("report", help="build report.json and report.md for a run")
    p.add_argument("run_dir")
    p.add_argument("--out", help="output directory (default: the run directory)")
    p.add_argument("--resamples", type=int, default=2000)
    p.add_argument(
        "--no-reference",
        action="store_true",
        help="skip the τ-bench and PandaLM reference analyses",
    )
    p.add_argument("--simulation", help="simulation.json to include")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("simulate", help="coverage, hero and gate-power simulations")
    p.add_argument("--out", required=True)
    p.add_argument("--reps", type=int, default=1000)
    p.add_argument("--harness-runs", type=int, default=30)
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("baseline", help="write a gate baseline from one config of a run")
    p.add_argument("run_dir")
    p.add_argument("--config", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_baseline)

    p = sub.add_parser(
        "gate", help="compare a run with a baseline (exit 0 pass, 1 block, 2 invalid)"
    )
    p.add_argument("--baseline", required=True)
    p.add_argument("--run-dir", required=True)
    p.add_argument("--config", required=True, help="config name of the candidate in the run")
    p.add_argument("--tolerance", type=float, default=0.02)
    p.add_argument("--mode", choices=["regression", "non_inferiority"], default="regression")
    p.add_argument("--max-cost-per-attempt", type=float)
    p.add_argument("--max-latency-p95-ms", type=float)
    p.add_argument("--summary", help="append the Markdown summary here (e.g. $GITHUB_STEP_SUMMARY)")
    p.add_argument("--decision-out", help="write the decision as JSON")
    p.set_defaults(func=cmd_gate)

    p = sub.add_parser("dashboard", help="build the self-contained HTML dashboard")
    p.add_argument("--report", required=True)
    p.add_argument(
        "--gate", action="append", metavar="NAME=FILE", help="a gate decision to show (repeatable)"
    )
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_dashboard)

    for name, text in (
        ("taubench", "analyse the vendored τ-bench trajectories"),
        ("agreement", "judge agreement on the PandaLM human labels"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--resamples", type=int, default=2000)
        p.add_argument("--out")
        p.set_defaults(func=cmd_reference)

    p = sub.add_parser("label", help="human labelling: export a blind sheet or import labels")
    lsub = p.add_subparsers(dest="action", required=True)
    q = lsub.add_parser("sample")
    q.add_argument("run_dir")
    q.add_argument("--out", required=True, help="directory for the sheet and its key")
    q.add_argument("--size", type=int, default=120)
    q.add_argument("--seed", type=int, default=7)
    q.set_defaults(func=cmd_label)
    q = lsub.add_parser("import")
    q.add_argument("sheet")
    q.add_argument("--key", required=True)
    q.add_argument("--out")
    q.set_defaults(func=cmd_label)

    p = sub.add_parser("demo", help="offline end-to-end pipeline into one folder")
    p.add_argument("--out", default="runs/demo")
    p.add_argument("--configs", default="configs")
    p.add_argument("--reps", type=int, default=1000)
    p.set_defaults(func=cmd_demo)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    from agent_eval_harness.config import ConfigError  # noqa: PLC0415
    from agent_eval_harness.runner import BudgetError  # noqa: PLC0415
    from agent_eval_harness.suites import SuiteError  # noqa: PLC0415

    args = build_parser().parse_args(argv)
    try:
        code: int = args.func(args)
    except (ConfigError, BudgetError, SuiteError, FileNotFoundError, ValueError) as exc:
        _say(f"error: {exc}")
        return EXIT_INVALID
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
