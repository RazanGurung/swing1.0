# External dependency contracts

Every item is managed outside Git and verified only by Codex on Ubuntu (REQUIRES_UBUNTU_VERIFICATION unless stated).

| Dependency | Status | Contract |
|---|---|---|
| Promotion, replay, economics, campaign exporter systemd units | EXTERNAL_MANAGED_DEPENDENCY | units recorded in the recovered archive; names must not start with `jev-`; slice `jevlabs.slice` |
| Capacity guard, `jevlabs.slice`, heavy-task lock | EXTERNAL_MANAGED_DEPENDENCY | shared by every launcher; absence makes a launcher refuse |
| Depth producers (paper depth worker) | EXTERNAL_MANAGED_DEPENDENCY | two pinned digests preserved in `leverage-lab/recovery.py`; both marked REQUIRES_UBUNTU_VERIFICATION, never rewritten to pass a check |
| Hyperliquid recovered history | PRIVATE_RUNTIME_CONFIGURATION | `<home>/hl-history-20261228/history.sqlite` or `REPLAY_RECOVERED_DB`; absent means canonical behaviour |
| Ollama benchmark | EXTERNAL_MANAGED_DEPENDENCY | private network, read-only weights, CPU/memory limits, sequential; versioned input/output contract in the Central Brain docs; never enabled by this release |
| Tailscale, LAN, HTTPS/WebSocket, PEZ token | PRIVATE_RUNTIME_CONFIGURATION | preserved; never stored in Git |
| Production secrets (`/etc/jev/*.env`) | PRIVATE_RUNTIME_CONFIGURATION | never read, copied or committed |
| Original research infrastructure (collectors, archive) | INCLUDED_IN_RELEASE (source) / REQUIRES_UBUNTU_VERIFICATION (deployed state) | unchanged |
| Dashboard activation and rollback scripts | INCLUDED_IN_RELEASE | `deploy/activate-*.sh`, `rollback-*.sh` (V3 receipt support is in the manifest) |
| Fusion pre-decision integration (`fusion_predecision.py`, `pre/`) | INCLUDED_IN_RELEASE; SUPERSEDED_WITH_EQUIVALENT for older copies | deployed `abe34a3-pre1` must not be overwritten by an older file |
| Anything in the recovered archive not listed above | MISSING or REQUIRES_UBUNTU_VERIFICATION | see UBUNTU_SOURCE_RECONCILIATION.md |
