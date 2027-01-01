# Migration plan

**No migration was written or executed.** The pure helpers need none. A future feedback-lifecycle store would be an additive, append-only table following migration m003 (`feedback_intake`, `feedback_consumption`). Preparing it without a caller would add an unused table, so it is deferred. Any migration must be rehearsed by Codex on a copy, never on the production database.
