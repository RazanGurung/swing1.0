#!/bin/sh
# Read-only post-install verification. Exit status is the number of failed checks. Never starts, stops or triggers anything.
#   sh verify-regime-engine.sh [--max-age-min 280]
# Labels only change when a 4h candle closes and the observer runs three times after each close, so "fresh" means within one candle plus margin (default 280 min).
set -u
HOME_DIR=${REGIME_HOME:-$HOME}
ROOT=${REGIME_ROOT:-$HOME_DIR/regime-lab}
PUB=$HOME_DIR/jev-lab/research/runtime/regime
MAXAGE=280; [ "${1:-}" = "--max-age-min" ] && MAXAGE=${2:-280}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
bad=0
ok(){ printf 'PASS  %s\n' "$*"; }
no(){ printf 'FAIL  %s\n' "$*"; bad=$((bad+1)); }
warn(){ printf 'NOTE  %s\n' "$*"; }

[ -L "$ROOT/current" ] && ok "release linked: $(basename "$(readlink "$ROOT/current")")" || no "no current release"
for u in regime-engine-observer regime-engine-analysis; do
  if systemctl --user is-active --quiet "$u.timer"; then ok "$u timer active ($(systemctl --user is-enabled "$u.timer" 2>/dev/null || echo transient))"; else no "$u.timer not active"; fi
  slice=$(systemctl --user show "$u.service" -p Slice --value 2>/dev/null || true)
  [ "$slice" = jevlabs.slice ] && ok "$u runs in jevlabs.slice" || no "$u is not in jevlabs.slice (is '${slice:-unknown}')"
  exec_line=$(systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null || true)
  case "$exec_line" in *jev-capacity/guard*) ok "$u starts through the shared guard";; *) no "$u does not start through ~/jev-capacity/guard";; esac
done
systemctl --user show regime-engine-analysis.service -p ExecStart --value 2>/dev/null | grep -q 'guard heavy' && ok "analysis participates in the shared heavy lock" || no "analysis is not a 'guard heavy' job"
systemctl --user show regime-engine-observer.service -p ExecStart --value 2>/dev/null | grep -q 'guard light' && ok "observer is a light job (independent of heavy training)" || no "observer is not a 'guard light' job"
if systemctl --user is-enabled --quiet regime-engine-observer.timer 2>/dev/null; then ok "starts automatically after boot (enabled)"; else warn "transient timers: will NOT restart after a reboot (install persistent units after the Track A window)"; fi

python3 -I - "$ROOT/state/regime.db" "$MAXAGE" <<'PY' || bad=$((bad+1))
import sqlite3, sys, time
p, maxage = sys.argv[1], int(sys.argv[2])
def say(ok, m): print(("PASS  " if ok else "FAIL  ") + m); return ok
try:
    d = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=1)
except sqlite3.Error as e:
    say(False, f"database not readable: {e}")
    sys.exit(1)
good = True
good &= say(d.execute("pragma integrity_check").fetchone()[0] == "ok", "database integrity_check ok")
good &= say(d.execute("pragma foreign_key_check").fetchall() == [], "foreign keys consistent")
good &= say(d.execute("select count(*) from sqlite_master where type='trigger' and name='regime_classifications_no_update'").fetchone()[0] == 1, "classification immutability trigger present")
now = int(time.time() * 1000)
for lane, limit in (("light", maxage), ("heavy", maxage)):
    last = d.execute("select started_ms,status from engine_runs where trigger_source='timer' and mode=? order by run_id desc limit 1", (lane,)).fetchone()
    if last:
        age = (now - last[0]) / 60000
        good &= say(age <= limit and last[1] in ("OK", "DEFERRED"), f"last scheduled {lane} run {age:.0f} min ago, status {last[1]}")
    else:
        good &= say(False, f"no timer-triggered {lane} run recorded yet (a manual test does not prove autonomous operation)")
    n = d.execute("select count(*) from engine_runs where trigger_source='timer' and mode=? and status='OK'", (lane,)).fetchone()[0]
    print(f"INFO  {n} completed scheduled {lane} runs on record")
for q, m in (("select count(*) from regime_classifications where provenance='PROSPECTIVE'", "prospective classifications"),
             ("select count(*) from regime_classifications where provenance='HISTORICAL_RECONSTRUCTION'", "historical reconstruction classifications"),
             ("select count(*) from regime_transitions", "confirmed transitions"), ("select count(*) from regime_mistakes", "mistakes recorded"),
             ("select count(*) from regime_experiments", "challenger experiments"), ("select count(*) from regime_incidents", "incidents (read them: CLASSIFICATION_DIVERGED or BAR_CHANGED_AT_SOURCE need attention)")):
    print(f"INFO  {m}: {d.execute(q).fetchone()[0]}")
bad_p = d.execute("select count(*) from regime_classifications where provenance='PROSPECTIVE' and registered_ms - source_close_ms > 1800000").fetchone()[0]
good &= say(bad_p == 0, "every PROSPECTIVE classification was registered within 30 minutes of its candle close")
early = d.execute("select count(*) from regime_classifications where classification_available_ms < source_close_ms or classification_available_ms < source_observed_ms").fetchone()[0]
good &= say(early == 0, "no label is available before its candle closed or was observed")
live = d.execute("select count(*) from regime_algorithms where role='incumbent'").fetchone()[0]
good &= say(live == 1, f"exactly one incumbent algorithm ({live})")
sys.exit(0 if good else 1)
PY

if [ -f "$PUB/manifest.json" ]; then
  age=$(( ( $(date +%s) - $(stat -c %Y "$PUB/manifest.json") ) / 60 ))
  [ "$age" -le "$MAXAGE" ] && ok "published snapshots fresh (${age} min old)" || no "published snapshots are ${age} min old"
  python3 -I - "$PUB" <<'PY' || bad=$((bad+1))
import json, sys
from pathlib import Path
pub = Path(sys.argv[1])
def say(ok, m): print(("PASS  " if ok else "FAIL  ") + m); return ok
good = True
man = json.loads((pub / "manifest.json").read_text())
gen = man["generated_at"]
for name, meta in man["data"]["files"].items():
    doc = json.loads((pub / name).read_bytes())
    if doc["generated_at"] != gen:
        good &= say(False, f"{name} belongs to a different publication than the manifest ({doc['generated_at']} vs {gen})")
good &= say(True, f"{len(man['data']['files'])} snapshot files, all from the manifest's publication" if good else "snapshot consistency problem above")
lab = json.loads((pub / "labels.json").read_text())
d = lab["data"]
good &= say(lab["schema_version"] == 1 and d["taxonomy"]["version"] == "regime-v1" and len(d["taxonomy"]["regimes"]) <= 24, "labels.json follows the regime-v1 contract (schema 1, <= 24 regimes)")
total = sum(len(a["labels"]) for a in d["assets"].values())
good &= say(total <= 50000, f"{total} labels (limit 50000 for every consumer)")
size = (pub / "labels.json").stat().st_size
good &= say(size <= 8 * 1024 * 1024, f"labels.json is {size/1e6:.2f} MB (limit 8 MiB)")
bad = [l for a in d["assets"].values() for l in a["labels"] if l["available_ms"] < l["start_ms"]]
good &= say(not bad, "no label is retroactively available")
good &= say(lab["production_activation"] is False and lab["mode"] == "SHADOW_ONLY", "shadow-only, production_activation false")
sys.exit(0 if good else 1)
PY
else no "no published snapshot"; fi

base="$ROOT/state/integrity-baseline.txt"
if [ -f "$base" ]; then
  cmp(){ k=$1; now=$2; was=$(grep "^$k=" "$base" | cut -d= -f2); [ "$was" = "$now" ] && ok "$k unchanged" || no "$k changed since the baseline"; }
  cmp crontab_sha "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp user_units_sha "$(ls -1 "$HOME_DIR/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp timers_sha "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^regime-engine-' | sort | sha256sum | cut -d' ' -f1)"
  cmp window_sha "$(sha256sum "$HOME_DIR/jev-lab/verification/window.json" 2>/dev/null | cut -d' ' -f1)"
else warn "no integrity baseline (install not run here?)"; fi
exit "$bad"
