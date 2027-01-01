# Consolidation into `main` (plan only; nothing was merged)

Facts: `master` is the default branch; `main` is a one-commit README history with no common ancestor; the release candidate contains all development history including `master`.

Recommended sequence, each step needing the owner's explicit approval:
1. Codex independently reviews and, after the freeze is lifted, verifies `release/jev-unified-v3-rc1`.
2. Open a pull request `release/jev-unified-v3-rc1` into `master` (shared history, an ordinary merge). Review, then merge with a merge commit so the branch ancestry stays visible. Do not squash: squashing would hide the per-engine history that the inclusion matrix relies on.
3. For `main`: its single commit has a different root. Preferred: keep `main` untouched and make `master` the release line, then ask the owner whether `main` should become the default. If `main` must carry the code, create a branch from `main`, merge `master` into it with `--allow-unrelated-histories` in a reviewed pull request (README conflict only), preserving both histories. Never force-push `main`.
4. Tag the merged commit; build artifacts are produced from the tag and recorded in the installed-release receipt.
Do not delete any branch after merging; the worktrees depend on them.
