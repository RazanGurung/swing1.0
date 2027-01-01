# Branch ancestry (read from Git, no code run)

Every feature and release branch in the repository is an ancestor of `feature/jev-closed-loop-integration` (`fb71a2c`); `git merge-base --is-ancestor` returned true for all of them and `git rev-list --count HEAD..<branch>` returned 0. Ancestry proves history, not that later changes preserved the behaviour: see SOURCE_INCLUSION_MATRIX.md for the functional review.

Not ancestors:
- `origin/recovery/ubuntu-source-20270101` (`62d0b94`): two commits, 308 added files, deliberately a reference archive of inert `.source` files. It must never be merged into an executable path.
- `origin/main` (`8c6a728`): one commit (README only), no common ancestor with any other branch (unrelated history). `master` (`e25fdc9`) is the default branch and an ancestor of everything.

Repository hygiene at this revision: no tracked `node_modules`; no tracked `*.db`, `*.sqlite`, `*.env`, `*.pem`, `*.key` files; the private regime `reference.json` and the calendar reference are excluded by `.gitignore`. A full pre-push inventory is in MAIN_CONSOLIDATION_PLAN.md.
