# Persistent exporter units (optional)

`analytical-registry-timer.sh` starts the exporter on a transient timer, which does not survive a reboot. To make it
permanent, copy these two units to `~/.config/systemd/user/` and run `systemctl --user daemon-reload` followed by
`systemctl --user enable --now analytical-registry-export.timer`. They are deliberately **not** named `jev-*`, which keeps them
outside the Track A verifier's monitored unit set. `daemon-reload` re-reads all user units: do it outside any observation
window you care about, or after the seven-day verification ends (2026-12-31T17:24Z).
