# Track A isolation

Nothing in this branch reads, writes or names Track A source, databases, verification files or protected files. A static test (`decision-evaluation/tests/test_correction.py::Safety`) rejects `track-a`, `/etc/jev`, `systemctl`, `daemon-reload`, `subprocess`, writes to Fusion tables and `drop table` in the new lineage and source modules.

Operational: the new verifier is read-only; no unit is created; no unit is named `jev-*`; no `daemon-reload`; no restart of `jev.service`; no crontab change. Persistent installation still requires `--track-a-verified` after the window (ends 2026-12-31T17:24Z). The Go routes are read-only GETs behind the existing token policy.
