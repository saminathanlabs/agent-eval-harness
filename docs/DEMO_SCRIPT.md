# Demo walkthrough: 3 minutes

A three-minute tour of the project, in the order a reviewer would see it. Every number comes from the committed demo run ([report.json](../evidence/demo/fixtures/report.json)).

| Field | Value |
|---|---|
| Length | About 3 minutes, seven parts |
| Setup | Terminal at the repository root with the virtual environment active; `runs/demo/dashboard.html` built with `make demo` (about 30 seconds); browser at 1440 px wide |
| Wording | The fixture agents are always called simulated agents. Their numbers are never presented as model results |

## 0:00 to 0:20. The problem

**Open:** README, the "What is real and what is simulated" table.

Teams that build AI agents change a prompt or a model and judge the change from one run of a few dozen tasks. Agents are random, so that call is mostly noise. Agent Eval Harness runs every task many times, puts a 95% interval on every number, checks the judge against people and blocks regressions in CI. The table separates what is real (recorded model trajectories from τ-bench, human labels from PandaLM) from what is simulated (agents with known success rates that test the harness itself).

## 0:20 to 0:50. One command, all offline

**Open:** terminal.

```bash
agent-eval suites verify
agent-eval demo --out runs/demo-live --reps 300
```

Seventy-six tasks, each file checked against a sha256 manifest. The demo runs three simulated agents five times on every task, builds the report, runs the statistics simulations and both gate checks. It uses no network and no API key and spends nothing. Paid runs need an explicit switch, a budget and a key, and a ledger reserves the worst-case cost before every call.

## 0:50 to 1:20. Intervals that hold up

**Open:** dashboard hero, then the Calibration section.

Each line in the hero is one simulated run with a known true rate of 70 percent; red lines missed it. The interval treats the task, not the attempt, as the unit, because attempts of the same task are correlated. Over a simulation grid it covers the truth 92 to 99 percent of the time, while the naive interval most evaluations use covers 84 to 90 percent. Every planted rate sits inside its interval.

## 1:20 to 1:55. Real models

**Open:** Real trajectories section: the interval plot, then the failure-type bars.

These are recorded runs of gpt-4o and Claude 3.5 Sonnet. Paired on the same 115 retail tasks, Claude 3.5 Sonnet is ahead by 8.8 points and the interval excludes zero. On airline the 4-point gap is inside the noise, so it is not a win. Requiring all four tries to succeed drops retail to 38 and 46 percent, which shows reliability as the larger problem. The most common failure in every run is a write with the wrong arguments: 40 percent of 797 failures, classified against the dataset's own ground-truth actions.

## 1:55 to 2:25. The gate

**Open:** Regression gate section, both verdict cards and the power curve. Then the terminal:

```bash
agent-eval gate --baseline runs/demo/baseline.json --run-dir runs/demo/gate-regressed --config candidate; echo "exit $?"
```

The gate blocks only when the whole 95 percent interval of the paired difference is below a 2-point tolerance. A no-op change passes. A planted 10-point regression is blocked with exit code 1. Every run prints the smallest drop it can detect, so a pass never claims more than the data supports.

## 2:25 to 2:45. The judge

**Open:** Judge agreement section.

An LLM judge is measured before it is trusted. On PandaLM the harness reproduces the published human agreement, then shows both recorded LLM judges below the 0.6 kappa bar. For this project's own suites, a blind labeling workflow is ready for 100 human labels; model reference labels for the sample are in [labels/](../labels/).

## 2:45 to 3:00. Close

**Open:** README "Quality" and "Security" sections, then AUDIT.md.

821 tests at 99 percent line coverage, strict typing, security scans and a locked supply chain in CI. Every claim maps to evidence in the audit file.

## Common questions

| Question | Answer |
|---|---|
| Why simulated agents? | They have a known truth, so they test whether the harness measures correctly. Real behavior comes from the τ-bench trajectories |
| Why not 1.96? | Many categories have few tasks; the t quantile with n − 1 degrees of freedom is honest at small n |
| Why does the no-op gate show +5 points on BFCL? | Noise on a different seed. The interval (−1.8 to +11.8) includes zero, and the minimum detectable effect of 11.6 says the comparison cannot see small changes |
| Is the in-domain judge validated? | Not against people. The method is validated on PandaLM; in-domain validation needs 100 human labels, and the workflow is in [LABELING.md](LABELING.md) |
