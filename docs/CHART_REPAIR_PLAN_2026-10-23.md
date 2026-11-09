# Chart audit repair plan — October 23, 2026

Repair the five findings in [the audit](LIGHTWEIGHT_CHARTS_AUDIT_2026-10-23.md), retaining the existing v5 chart, native panes, immediate resident-history paint, and owned cancellation.

1. **Canonical/native consistency (F1):** detect retained-prefix changes independently of projected append order. Cover both rollover orders, native rows, and fractional viewport preservation.
2. **Candle provenance and recovery (F2/F3):** preserve per-series proof outside row arrays; distinguish receipt/live/verified times; send the requested repair range; clear repair only on covering evidence; report upstream retention loss explicitly. Keep resident history visible while an owned refresh verifies it.
3. **Gap and projection semantics (F4/F5):** verify every noncontiguous exchange bucket, including one missing minute; retain exchange open once known while maintaining the existing display-only quote-following close. Identify estimated candle data in diagnostics and correct stale comments.
4. **Endpoint efficiency:** recheck the candle store after admission so queued requests can reuse a completed read. Keep visible/prefetch lanes isolated.
5. **Regression checks:** add focused behavioral tests, then run the frontend suite and applicable fresh backend/race checks. Keep listener restrictions distinguishable from code failures.
6. **Release and live validation:** rebuild frontend and signed server; run isolated chart/recovery smoke with no trading credentials. Add real-library regression checks for native rollover behavior where the browser fixture permits.
7. **Cleanup and documentation:** remove only task-owned temporary build/cache debris, retain runnable release and validation evidence, and update chart runtime/audit Markdown with exact outcomes and remaining limitations.

Steps 1–7 are complete. The full isolated suite passed after the live follow-up repairs. See [implementation and final validation outcomes](CHART_REPAIR_2026-10-23.md). No deployment or live orders were performed.
