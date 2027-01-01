# Feature flags

Every addition in this branch is **inert**: the new functions are pure and unreferenced by any run, so there is no flag to enable and no behaviour to switch on. Existing switches are unchanged: `configuration/specialist_feedback.enabled` (rehabilitation), the autonomy flag (promotion-lab), economics params default off, promotion OBSERVE_ONLY.

Stages 0-8 (disabled through prospective validation) were **not** implemented as a flag ladder. When a caller is written to use these helpers, it must be introduced behind its own operator-created flag file following the existing pattern.
