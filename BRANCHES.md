# Branches

## Rules

1. This repository is private and stays private. Nothing is ever made public.
2. `main` holds released work only. Every major change is built on its own branch named `build/v<number>-<what changed>` and merged into `main` when its checks pass.
3. Commits, pushes, merges and tags on these branches go ahead without a separate approval. Deleting a branch, a tag or the repository, and any change to the repository's visibility, need the owner's explicit yes.
4. Before every push, the repository's visibility is checked and must read `private`.
5. Every branch gets a line in the log below when it is created and when it is merged.
6. Commit messages follow Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

## Log

| Branch | Created | Purpose | Status |
|---|---|---|---|
| `main` | 2026-12-07 | Default branch | Holds the planning docs; receives v1 on merge |
| `build/v1-harness` | 2026-12-07 | v0.1.0: planning docs, harness, tests, CI, evidence, browser test, audit | Merged into `main` on 2026-12-07 after the audit (merge `d0e496b`). Tag `v0.1.0` not pushed yet |
