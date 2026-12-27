# Rollback

* Engines: the existing `deploy/rollback-*.sh` scripts switch the `current` link to the previous release. Migration `m002` is additive and append-only; the previous release ignores the extra tables, so no database downgrade is needed or attempted.
* Web: redeploy the previous Go binary and `web/dist`.
* Proposals already written to the research inbox are inert data. A Fusion release without the consumer never reads the inbox, so they simply wait; Decision Evaluation then reports `PROPOSAL_CONSUMER_NOT_DEPLOYED`.
* A correction-derived Fusion promotion is rolled back automatically by monitoring. A manual rollback is `set_meta primary_portfolio_id = previous_primary_portfolio_id` through Fusion's own tooling, never by editing a database.
