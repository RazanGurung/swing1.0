# Codex handoff

Read README.md first. Nothing was run; please treat every statement as source-read. Verify on Ubuntu: production database versions and paths, the shared sandbox files, the two depth-worker digests, the replay constants, the presence of promotion, replay, economics and exporter units, and the regime and calendar references. Then run the acceptance matrix after the freeze is lifted. Migrations apply at engine start; use `deploy/migration_orchestrator.py` (untested) and stop writers first. Rehabilitation's rollback needs a database restore.
