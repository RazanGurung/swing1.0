# Systemd Reconciliation

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written. Production observations are supplied by Codex (read-only) and are marked as such.

## Production observations (Codex, read-only, 2027-01-01)
28 loaded transient timers each have a persistent timer and service pair on disk; persistent startup links exist; user lingering is enabled; an actual reboot has not been tested. The earlier claim that the deployed units would vanish at reboot is therefore **superseded**: a transient loaded unit does not show that no persistent replacement exists. No reinstall is proposed on that basis.

## Schedule differences (19 timers)
`timer-reconciliation.tsv`. For 13 timers the OnCalendar expression is identical and the repository template only adds `OnBootSec`; for 6 the OnCalendar differs. The recovered deployment schedule stays the compatibility reference for all 19, because no source shows the template is newer. The current production schedule is not invented: whether the persistent on-disk definition equals the loaded transient one is for Codex. Decision timing (collection, forecasts, Regime/Risk/Execution consultation, Fusion, settlement, evaluation, correction) must not be reordered. `jevlabs.slice`, `~/jev-capacity/guard` and the resource limits are preserved.

## Duplicate prevention
One installation source per operation: existing persistent definitions and links are authoritative, and the per-engine installers must not install a second timer for an operation that already has one.
