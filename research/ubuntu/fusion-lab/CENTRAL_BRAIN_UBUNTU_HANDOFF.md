# Central Brain — Ubuntu handoff for Codex

Branch `feature/jev-autonomous-central-brain` (worktree `jev-autonomous-central-brain`). Nothing here has been pushed, merged or deployed; Ubuntu was never contacted. This is what Codex needs to verify and, if it chooses, deploy. Everything ships **disabled**.

## What is in the change

| area | files (all under `research/ubuntu/fusion-lab/` unless noted) |
|---|---|
| Provider contract v2 (client side) | `reasoning_contract.py`, `reasoning_providers/spool.py`, `reasoning_providers/ollama.py`, `reasoning_run.py` |
| Reflection, accountability, reconciliation | `brain_reflection.py`, `central_view.py` (`resolve_directional`), `brain_learning.py` |
| Rejected-decision learning | `brain_investigation.py`, `brain_skills.py` |
| Failed-correction path | `brain_bridge.py`; promotion-lab `promotionlab/brainquestions.py` |
| Publishing | `publish.py` (`_brain_docs`: `brain.json`, `brain_specialists.json`, `brain_investigations.json`) |
| Hook | `analysis.py`: two guarded calls inside the existing analysis task, both gated by `fusion_meta` flags |

No new daemon, timer, scheduler, engine, market-data archive, or inference service.

## Migrations (additive, versioned, idempotent, append-only)

`m005` reflections, specialist outcomes and skills, `m006` skill-proposal and research-question links to the existing receiver, `m007` `brain_learning_progress`, `m008` `brain_failure_investigations`. Each table has immutability triggers. **Apply to a copy of the production Fusion database first**, run the suite's `migrate` twice (it must be a no-op the second time), confirm `max(version) = 8` and that the original tables' row counts are unchanged.

## Flags (all default off, stored in `fusion_meta`)

* `brain_learning_enabled`: reflection, specialist reconciliation, skill discovery/validation. Needs the Central ledger readable (read-only) for directional outcomes; without it opportunities stay `PENDING_EVIDENCE`.
* `brain_challenger_bridge_enabled`: bridges validated skills and abstention findings into the existing inbox → `CR.normalise` → `CR.review` → `CR.ingest` receiver, and runs the failed-correction investigation.
* reasoning `enabled` (config): the multi-model deliberation layer. Leave `false` until Track A's observation ends and the conformance run passes.

Enabling any of these is a decision for the project owner, not a deployment step.

## Compatibility already preserved (do not overwrite)

Fusion pre-decision risk/execution integration (`fusion_predecision.py`), Central-vs-Fusion paired replay, participation-difference investigation, alternative-correction sensitivity testing, evidence-integrity adapters, missing-source safeguards, shared resource protection, network isolation (`SystemCallFilter=~@network-io`), the frozen protocol, the 100-opportunity / 16-week promotion gates, the 20× ceiling, paper-only. This branch does not edit any of the Ubuntu-only files; if a merge conflicts with them, the Ubuntu version wins and the hook in `analysis.py` is re-applied by hand.

## Verification Codex should run

1. **Local suites**, from each lab directory: `python -B test.py` (fusion-lab, 416 expected), `python -B -m unittest discover -s tests` in `replay-lab` (142) and `promotion-lab` (255). Expect all OK. `test_publish_safety.py` must still pass: it forbids network, subprocess and file-writing capability outside `reasoning_providers/`, `publish.py` and `resources.py`.
2. **Migrations on a copy** (above).
3. **Read-only against real data, learning enabled on the copy only**: run one analysis tick, then read `brain.json`. Check `counts` against the database directly (decisions, rejected opportunities, reflected, specialist assessments). Expect missing values to be `null` / "unavailable", never `0`. Expect specialist assessments = 6 × distinct reconciled opportunities, not 6 × decisions.
4. **Resolver check**: pick a few `PENDING_EVIDENCE` rows and confirm in Central's ledger that `y`/`scored` are indeed null or later than `now`; pick a few `RESOLVED` rows and confirm `at` lies in `[B(slot+1), B(slot+2))` and `target_ms = (slot+2)B` with `B = 14 400 000`.
5. **Provider conformance** (`REASONING_PROVIDER_CONTRACT.md`): twelve checks three ways (idle, contended, after runner restart) plus the manual crash, orphan and memory-pressure drills. Until that passes on the real runner, leave reasoning disabled. **No real Ollama inference has been run by this branch.**
6. **Resource check**: confirm the learning tick is bounded (`reflect_limit` 50, reconcile limit 100, at most 3 skill proposals, failure investigations limit 2) and runs inside the existing guard / `jevlabs.slice`.
7. **Isolation**: confirm Track A, the Fusion policy, promotion state and Central are unchanged (hashes before/after).

## Deploy and rollback

Deploy only after step 1–7 pass and the owner approves: copy the changed files, run the migration, leave all flags off, verify `brain.json` reports `enabled: false` and no change in decisions. Rollback: unset the flags (everything becomes inert; the new tables are append-only and harmless), then restore the pre-migration database copy only if the schema itself must be removed. No change to decisions, positions or policy needs reverting because none is made.

## Open items for Codex or the owner

* Dashboard pages (Go routes, `nav.js`, `pages.js`) are not built; only the data documents exist.
* Specialist model version is absent from Fusion's decision inputs; accountability is by specialist name.
* Cross-asset harm detection for corrections: not implemented.
* LLM deliberation is not scheduled; the trigger selector exists but nothing calls the provider in the learning loop.
* All evidence so far is synthetic. The audit snapshot figures (52 decisions, 0 trades, 34 reflectable rejections, 204 recoverable assessments) appear only in tests.
* If Central's two evaluators disagree on a slot, that opportunity stays `PENDING_EVIDENCE` indefinitely; this is reported in the backlog, not hidden.
