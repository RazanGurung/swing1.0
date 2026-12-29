# Known limitations

- **Lineage** stays unavailable on Ubuntu until the Decision Evaluation publisher is upgraded; the dashboard says so rather than showing zeros.
- **Campaign exporter fields not published** (the dashboard shows "Not published", never an estimate): last-job-attempt time, historical trade counts and
  P&L, ETA. Requesting `last_attempt_utc` would let the page distinguish a stalled campaign from a healthy exporter.
- **Brier comparison** shows lower-is-better accuracy only; it does not show that anything became more profitable.
- **Section count**: this release's checker reports 142 sections, Codex's audit 146; the difference is how sections are enumerated.
- **Go tests on Windows** (30 failures in `internal/handlers/websocket`, `internal/infrastructure/domprofile`, `internal/preferences`, `internal/services`):
  27 are "sync <dir>: Access is denied" (directory fsync is not permitted on Windows) and the rest assert POSIX mode 0600. None of that code changed in this
  release; they need a Linux run to confirm, which was not available locally (WSL has no Go toolchain).
- **Browser verification used a stub** serving committed fixtures, not live data or the real Go server.
- **Not verified**: a live run of preflight/research-compat/activation on Ubuntu (not permitted from here), live authenticated section content.
- **Repository hygiene**: commit `9769c56`, already pushed on earlier branches, contains 2,621 third-party files under `web/src/node_modules` that I
  committed by mistake; `c0e2357` removes them and ignores `node_modules/`, but they remain in the history of branches that contain `9769c56`.
- Deployed economics release has a missing-Fusion-database crash in `safe_source`; fixed here only.
