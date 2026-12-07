# Pre-release secret and data scan

| Field | Value |
|---|---|
| Date | 2026-12-07 |
| Purpose | Confirm the repository holds no credentials or private data before it is made public |
| Scope | Working tree, every commit reachable from any branch or tag (15 commits, 270 distinct file versions), commit messages and the `v0.1.0` tag message |
| Result | **Pass.** No credentials, tokens, private keys, `.env` files or private data found |

## Method

1. **detect-secrets 1.5.0** (Yelp), `--all-files`, run over every file version in history, extracted with `git rev-list --all --objects` and `git cat-file`.
2. **Pattern scan** over the same file versions and all commit messages, covering:
   - Anthropic, OpenAI, GitHub, AWS, Google, Slack, Hugging Face, Stripe, npm, SendGrid, Twilio and PyPI key formats
   - PEM private key headers, JSON Web Tokens and Google service-account files
   - credentials inside URLs, bearer tokens, and `key`, `secret`, `token` or `password` assignments with a literal value
3. **Private data scan** for email addresses, phone numbers, IP addresses, absolute home-directory paths, identity and health terms, and employer or client names.
4. **Repository scanner**, `python scripts/scan_secrets.py`: no findings in 164 files.
5. **Image metadata.** All 13 screenshots, in every version in history, were checked for EXIF, XMP and embedded text chunks. None carry camera, location, user or host metadata. They show the dashboard viewport only.
6. **Commit identities.** Every commit's author and committer is a no-reply address. After the history rewrite, every commit's author and committer is the owner's GitHub no-reply address. No personal email address appears in history.

## Re-scan of the release state

The release-readiness changes (documentation, CI, Docker, labels) were scanned again on 2026-12-07, before the push to `main`:

1. detect-secrets over the whole working tree: only the hash, CSP and test-fragment findings listed below.
2. The pattern and private-data scans over every added or changed file and the new commit messages: no findings.
3. `python scripts/scan_secrets.py`: no findings in 167 files.

The history was then rewritten to change commit authorship only. Every rewritten commit has the same tree as the scanned original ([BRANCHES.md](../../BRANCHES.md#history-rewrite)), so the full-history scan above still covers its file contents. The rewritten commit messages were scanned again with the pattern and private-data scans: no findings.

The owner's label for `L0016` was then added in one more commit on `build/v2-public-readiness`. `python scripts/scan_secrets.py` was run again on the tree, and the changed lines and commit message were checked for keys, tokens and email addresses: no findings.

## Scan after the second history rewrite

The history was then rewritten a second time, to remove two review transcripts and build-environment notes from older versions of the documents ([BRANCHES.md](../../BRANCHES.md#history-rewrite)). That rewrite only removed or reworded text. The rewritten history was scanned again on 2026-12-07:

1. Every file version reachable from any branch or tag (21 commits, 301 distinct file versions), every commit message and the `v0.1.0` tag message, with the key patterns from `scripts/scan_secrets.py` and a check for `.env` files: no findings.
2. The same file versions and messages for email addresses, IP addresses and home-directory paths: only the fictional dataset addresses and the `/home/user` paths listed below, and `example.com` placeholder addresses in the synthetic test world and the demo outputs.
3. `python scripts/scan_secrets.py` on the working tree: no findings in 167 files.
4. Every commit's author and committer, and the tag's tagger, is the owner's GitHub no-reply address.

## Findings and disposition

| Finding | Where | Disposition |
|---|---|---|
| 64- and 40-character hex strings | Dataset manifests, run manifests, baselines, `scripts/fetch_data.py` | SHA-256 file hashes and git commit ids used for provenance. Not secrets. |
| Base64 strings | `evidence/demo/dashboard.html` | SHA-256 hashes in the Content-Security-Policy header. Not secrets. |
| Key-shaped test values | `tests/test_judge.py`, `tests/test_runner.py` | Built at run time from fragments (`"sk-" + "ant-" + "z" * 30`) to test the redactor. Not real keys. |
| Customer names, emails and dates of birth | `src/agent_eval_harness/data/taubench/*.jsonl` | Fictional users from the public τ-bench dataset (MIT), shipped as the benchmark publishes them. Not real people. |
| `/home/user` paths | First line of each file in `evidence/checks/` | Generic build-machine path recorded with the command. No personal username. |
| Owner name | `LICENSE`, `NOTICE`, `pyproject.toml`, `README.md` | Intended copyright and authorship. |

No employer, client or customer data, and no internal hostnames, were found.

## Ongoing protection

- CI runs `scripts/scan_secrets.py` before any dependency is installed.
- `.gitignore` and `.dockerignore` exclude `.env`, `.env.*`, `*.pem` and `*.key`.
- The harness reads API keys only from the environment and redacts them from traces.
