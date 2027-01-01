# Systemd Reconciliation

Verification status: NOT_RUN_TESTING_FREEZE. Nothing below was executed, built, compiled or browser-checked; it describes source as written.

`deploy/ubuntu-v3/unit-authority.tsv` (68 rows): 38 units exist both as repo templates and deployed captures, 28 are deployed only, 2 are repo only. 56 deployed captures are systemd-run transient units and are lost at reboot. 19 timer schedules differ from the repo templates. Codex must decide which schedule is authoritative before a persistent install.
