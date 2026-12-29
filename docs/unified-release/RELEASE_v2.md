# JEV unified intelligence release v2 — handoff for Codex

Branch `release/jev-unified-intelligence-v2` (worktree `Desktop\jev-unified-dashboard`), based on
`feature/autonomous-trade-economics` @ 9769c56. Every other feature/release branch is an ancestor of
that commit, so nothing needed merging. Local only: not pushed, merged or deployed.

## What changed

- Research Lab navigation regrouped into 9 sections (Overview, Paper Trading, Central Intelligence,
  Decision Fusion, Models & Engines, Research Lab, Learning & Evolution, Historical Testing,
  Data & System Health). All earlier pages are kept.
- New pages: Executive Intelligence, Decision Explorer, Learning Lifecycle, Engine & Model Registry,
  Historical Campaign, Data & Infrastructure Health (`web/src/research-lab/pages-unified.js`).
- Paper Trading selector gained Risk Intelligence, Entry & Exit Intelligence and Trade Economics,
  labelled HYPOTHETICAL — NOT EXECUTED (these engines have no ledger).
- Trade Economics "Why trades were rejected" now shows what would have changed each decision.
- Table headers now follow their column's alignment (`th.n` right-aligned like `td.n`).
- Go: read-only `/api/research/campaign/{summary,batches,accuracy,holdout}` (authenticated by the
  global token middleware; route guard now 179). Env `PEZ_RESEARCH_CAMPAIGN_DIR`.

## Not done / blockers

- **Ubuntu read-only audit NOT PERFORMED**: `rajanai` timed out (192.168.1.97:22). Deployed schemas,
  `~/historical-campaign-v1/` layout and server-specific fixes were not re-inspected. Nothing in this
  branch touches the files listed as Ubuntu-deployed (leverage-lab recovery/settlement/launch,
  depth-paper-v1, depth-evidence-v1, fusion-lab pre-decision/receiver, replay wrappers).
- Campaign exporter not implemented: see `docs/HISTORICAL_CAMPAIGN_EXPORT_CONTRACT.md`.
- "Markets" is a terminal view, not a Research Lab section; not duplicated.
- Unavailable (shown as such): per-engine next-run time, live mark/funding/book coverage telemetry,
  unrealized P&L for portfolios that do not publish it.

## Deployment / rollback (for Codex)

1. Back up the current web build and Go binary. 2. Stage the branch; build `web` and the server.
3. Optional: add `PEZ_RESEARCH_CAMPAIGN_DIR` only when an exporter exists. 4. Restart only the
web service in the approved window (not before Track A ends, 2026-12-31T17:24Z, for protected
units). Rollback: restore the backed-up build/binary; no data migration exists.

## Feature classification

| Feature | Status |
|---|---|
| Executive Intelligence, Decision Explorer, Lifecycle, Registry, Health pages | IMPLEMENTED — verified in browser on fixtures and a real economics publication; live Ubuntu data unverified |
| Paper Trading selector (existing portfolios) | COMPLETE_AND_VERIFIED on fixtures |
| Paper Trading Risk / Entry-Exit / Economics views | PARTIALLY_IMPLEMENTED (hypothetical only; no ledgers exist) |
| Historical Campaign view | IMPLEMENTED_AWAITING_DATA (exporter missing) |
| Trade Economics pages | COMPLETE_AND_VERIFIED on fixtures |
| Learning lifecycle: promotion → Fusion adoption | DISCONNECTED stages shown explicitly |
| Markets section | NOT_IMPLEMENTED (terminal, out of scope) |
| Ubuntu compatibility audit | NOT PERFORMED |
