# Demo script: 3 minutes

| Field | Value |
|---|---|
| Length | 3:00, about 430 spoken words |
| Setup | Terminal at the repository root with the venv active; `runs/demo/dashboard.html` already built with `make demo` (it takes about 30 seconds, so build it before recording); browser at 1440 px wide |
| Rule | Say "simulated agents" every time the fixture numbers are on screen. Never call them model results |

## 0:00 to 0:20. The problem

**Show:** README, "What is real and what is simulated" table.

**Say:** "Teams that build AI agents change a prompt or a model and judge it from one run of a few dozen tasks. Agents are random, so that call is mostly noise. Agent Eval Harness runs every task many times, puts honest error bars on every number, checks the judge against people, and blocks regressions in CI. First, what is real here: real model trajectories from τ-bench, real human labels from PandaLM, and simulated agents with known success rates that I use to test the harness itself."

## 0:20 to 0:50. One command, all offline

**Show:** terminal.

```bash
agent-eval suites verify
agent-eval demo --out runs/demo-live --reps 300
```

**Say:** "Seventy-six tasks, each file checked against a sha256 manifest. The demo runs three simulated agents five times on every task, builds the report, runs the statistics simulations and both gate checks. No network, no API key, zero spend. Paid runs need an explicit flag, a budget and a key, and a ledger reserves the worst-case cost before every call."

## 0:50 to 1:20. Error bars that hold up

**Show:** dashboard hero, then the Calibration section.

**Say:** "Each line in the hero is one simulated run with a known true rate of 70 percent. Red lines missed it. The interval treats the task, not the attempt, as the unit, because attempts of the same task are correlated. In a simulation grid it covers the truth 92 to 99 percent of the time; the naive interval most evals use covers only 84 to 90. Here every planted rate sits inside its interval."

## 1:20 to 1:55. Real models

**Show:** Real trajectories section: interval plot, then failure-type bars.

**Say:** "These are real recorded runs of gpt-4o and Claude 3.5 Sonnet. Paired on the same 115 retail tasks, Sonnet is ahead by 8.8 points, and the interval excludes zero. On airline the 4-point gap does not, so it is not a win. Asking all four tries to succeed drops retail to 38 and 46 percent: reliability is the real problem. The most common failure, in every run, is a write with the wrong arguments, 40 percent of 797 failures, classified against the dataset's own ground-truth actions."

## 1:55 to 2:25. The gate

**Show:** Regression gate section, both verdict cards and the power curve. Then terminal:

```bash
agent-eval gate --baseline runs/demo/baseline.json --run-dir runs/demo/gate-regressed --config candidate; echo "exit $?"
```

**Say:** "The gate blocks only when the whole 95 percent interval of the paired difference is below a 2-point tolerance. A no-op change passes. A planted 10-point regression blocks, exit code 1. Every run prints the smallest drop it can detect, so a pass never pretends to be more than it is."

## 2:25 to 2:45. The judge

**Show:** Judge agreement section.

**Say:** "Before trusting an LLM judge, measure it. On PandaLM the harness reproduces the published human agreement, then shows both recorded LLM judges below the 0.6 kappa bar. For my own suites, a blind labeling workflow is ready for 100 labels."

## 2:45 to 3:00. Close

**Show:** README "Quality" and "Security" sections, then AUDIT.md.

**Say:** "Eight hundred eighteen tests at 99 percent coverage, strict typing, security scans and a locked supply chain in CI. Every claim maps to evidence in the audit file. That is Agent Eval Harness."

## Backup answers

| Question | Answer |
|---|---|
| Why simulated agents? | They have a known truth, so they test whether the harness measures correctly. Real behavior comes from the τ-bench trajectories |
| Why not 1.96? | Many categories have few tasks; the t quantile with n − 1 degrees of freedom is honest at small n |
| Why does the no-op gate show +5 points on BFCL? | Noise on a different seed. The interval (−1.8 to +11.8) includes zero, and the MDE of 11.6 says the comparison cannot see small changes |
| Is the in-domain judge validated? | No. The method is validated on PandaLM; in-domain needs 100 human labels, and the workflow is in docs/LABELING.md |
