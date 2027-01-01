# Release overview

- Release candidate branch: `release/jev-unified-v3-rc1`, cut from `feature/jev-closed-loop-integration` at `fb71a2c`.
- Decision Fusion is the central decision-making brain. Original Central Intelligence stays as an independent benchmark.
- This candidate adds no engine and no feature. It adds release engineering only: a migration coordinator (`deploy/migration_orchestrator.py`, written and never run), a release manifest, the authoritative upgrade path and the documents in this directory.
- Initial release behaviour is conservative: existing collection, recovery, research engines, Fusion paper trading, correction shadow activity and the Central benchmark are preserved; economics stays observe-only; automatic promotion, LLM deliberation, specialist-feedback activation and new decision influence stay disabled; the leverage ceiling is 20x; live-money trading is prohibited.
- Separate states, never merged: code installed, database migrated, scheduled, running, connected, contributing, independently validated, authorised to influence paper trading.
- Readiness: `READY_FOR_INDEPENDENT_REVIEW`. Not production-ready: nothing has been verified.
