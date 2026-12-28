# Deployment and rollback (for Codex; nothing here has been run on Ubuntu)

Order: (1) merge-ready branch `feature/autonomous-historical-replay` → stage; (2) `deploy/install-replay-engine.sh --dry-run`, then `--staged`; (3) `deploy/verify-replay-engine.sh <staged dir>`; (4) `--transient`
runs one inventory task under `systemd-run` with `Slice=jevlabs.slice`, `CPUQuota=20%`, `MemoryMax=384M`; (5) link `current`, and only after Track A's window and installation restriction are verified by a person, Codex
installs the `replay-engine-inventory` and `replay-engine-publish` user timers. Unit names deliberately do not start with `jev-`. Persistent mode is refused by the script without `--track-a-verified`
and is not scripted at all in this release. Go: new read-only `/api/research/replay/{summary,coverage,experiments,parity,verification,incidents}`; env `PEZ_RESEARCH_REPLAY_DIR` (default
`<parent of research dir>/replay`); staleness 48 h; the route inventory and API route policy are updated. Recovered archive: set `REPLAY_RECOVERED_DB` or leave the default
`<home>/hl-history-20261228/history.sqlite`; absent file ⇒ exactly the canonical behaviour.

Rollback: `deploy/rollback-replay-engine.sh` (prints), `--apply` stops/removes only `replay-engine-*` user units and the `current` link. State, publications, Track A, jev-lab and every production database are never touched.
No sudo, no `daemon-reload` outside persistent installation, no crontab edit, nothing under `/etc`, never `/etc/jev/lan.env`.
