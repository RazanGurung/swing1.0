# Codex handoff (no deployment performed)

Entry point: the existing `Controller.tick` (sync -> follow-up -> behaviour screen -> questions -> autonomy). Configure `sync_upstream_db` in pm_meta to the live promotion DB; default is the standard live path (SAME_SOURCE when identical).
Needed from Codex: the deployed 128 MiB leverage adapter source and shadow workspaces (`correction-shadow-efe62e8`, `-f43e4ce`), the Decision Evaluation `493692d-lineage-inbox1` release. V1 inbox files are only read.
Migration m007 applies on first open; additive; rollback = stop the tick and drop the `ev_sync_*`, `ev_question_*`, `ev_knowledge`, `ev_behavior_screens` tables.
Verify: `cd research/ubuntu/promotion-lab && python -B -m unittest discover -s tests` (307). Resources: reads only; bounded snapshots; no network. Limitations: see CENTRAL_BRAIN_ACCEPTANCE.md.
