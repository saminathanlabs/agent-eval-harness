# Branches

## Rules

1. `main` holds released work only. Every major change is built on its own branch named `build/v<number>-<what changed>` and merged into `main` when its checks pass.
2. Deleting a branch, a tag or the repository, and any change to the repository's visibility, need the owner's explicit approval.
3. Before the repository's visibility changes, the working tree and the full history are scanned for secrets and private data. The record is in [evidence/checks/pre-release-secret-scan.md](evidence/checks/pre-release-secret-scan.md).
4. Every branch gets a line in the log below when it is created and when it is merged.
5. Commit messages follow Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`, `ci:`).

## Log

| Branch | Created | Purpose | Status |
|---|---|---|---|
| `main` | 2026-12-07 | Default branch | Holds released work: v1 merged at `0b5c7a8`, release readiness on 2026-12-07 |
| `build/v1-harness` | 2026-12-07 | v0.1.0: planning docs, harness, tests, CI, evidence, browser test, audit | Merged into `main` on 2026-12-07 (merge `0b5c7a8`) |
| `build/v2-public-readiness` | 2026-12-07 | Release readiness for the public repository: documentation clean-up, model reference labels, Docker build in CI, pre-release secret scan | Landed on `main` on 2026-12-07 |
| `docs/ci-verified` | 2026-12-07 | Record the passing CI run, including the Docker image, in the README, audit and test report | Merged into `main` on 2026-12-07 |

## Visibility

The repository was private during the build. On 2026-12-07 the owner decided to make it public once the pre-release secret scan passed.

## History rewrite

On 2026-12-07, before the repository was made public, the history was rewritten twice:

1. To set the owner as the author and committer of every commit. Each commit kept its tree.
2. To remove two review transcripts, replaced by the [design review](docs/design-review.md), and build-environment notes from older versions of the documents. Apart from this file and the [scan record](evidence/checks/pre-release-secret-scan.md), the files on `main` did not change.

Evidence files and documents written before the rewrites cite the original commit IDs. This table maps them to the published commits.

| Original | Published | Subject |
|---|---|---|
| `da81f25` | `d07eae5` | docs: plan the agent eval harness (PRD, epics, design, architecture, reviews) |
| `3e5c3cf` | `f28781f` | feat: agent eval harness v0.1 (runner, stats, gate, judge, taxonomy, dashboard) |
| `cf3aa88` | `b722227` | docs: statistics, labeling, write-up and demo script; format the code |
| `f2cbd60` | `e6bdcf3` | evidence: demo run and check outputs at cf3aa88; committed gate baseline |
| `7fbe68b` | `69904dd` | fix(dashboard): readable bar and interval labels on phones |
| `5ae800f` | `d1447e5` | fix(dashboard): unreadable report data updates the header and hides the table button |
| `9cc48c0` | `ca468b8` | test(browser): record browser, Playwright and dashboard hash with the results |
| `6aed9f1` | `e7bfe1e` | fix(dashboard): button borders meet 3:1 contrast; check colour contrast in CI |
| `cab14e5` | `b5cc498` | test(browser): check every chart mark's tooltip on keyboard focus |
| `1c2cb14` | `6df4336` | test(browser): compare the tooltip value with its row in the table view |
| `d7d15a7` | `7b9b1a8` | docs: test report and audit; demo evidence regenerated at 6aed9f1 |
| `a301830` | `fd9fb14` | evidence: all 21 checks re-run at d7d15a7; repository visibility check |
| `d0e496b` | `0b5c7a8` | Merge build/v1-harness: agent eval harness v0.1.0 |
| `116bef5` | `5b9904f` | docs(branches): record the v1 merge; the release tag is not pushed yet |
