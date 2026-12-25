#!/bin/sh
# Read-only post-install verification. Exit status is the number of failed checks. Never starts, stops or triggers anything.
#   sh verify-rehabilitation.sh [--max-age-min 15]
set -u
HOME_DIR=${REHAB_HOME:-$HOME}
ROOT=${REHAB_ROOT:-$HOME_DIR/rehabilitation-lab}
PUB=$HOME_DIR/jev-lab/research/runtime/rehabilitation
MAXAGE=15; [ "${1:-}" = "--max-age-min" ] && MAXAGE=${2:-15}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
bad=0
ok(){ printf 'PASS  %s\n' "$*"; }
no(){ printf 'FAIL  %s\n' "$*"; bad=$((bad+1)); }
warn(){ printf 'NOTE  %s\n' "$*"; }

[ -L "$ROOT/current" ] && ok "release linked: $(basename "$(readlink "$ROOT/current")")" || no "no current release"
if systemctl --user is-active --quiet rehabilitation-engine.timer; then ok "timer active ($(systemctl --user is-enabled rehabilitation-engine.timer 2>/dev/null || echo transient))"; else no "rehabilitation-engine.timer not active"; fi
if systemctl --user is-enabled --quiet rehabilitation-engine.timer 2>/dev/null; then ok "starts automatically after boot (enabled)"; else warn "transient timer: will NOT restart after a reboot (install persistent units after the Track A window)"; fi

python3 -I - "$ROOT/state/rehabilitation.db" "$MAXAGE" <<'PY' || bad=$((bad+1))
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
v = d.execute("pragma user_version").fetchone()[0]
good &= say(v >= 1, f"schema version {v}")
now = int(time.time() * 1000)
last = d.execute("select started_ms,status,trigger_source from engine_runs where trigger_source='timer' order by run_id desc limit 1").fetchone()
if last:
    age = (now - last[0]) / 60000
    good &= say(age <= maxage and last[1] in ("COMPLETED", "DEFERRED"), f"last scheduled (timer-triggered) run {age:.1f} min ago, status {last[1]}")
else:
    good &= say(False, "no timer-triggered run recorded yet (a manual test does not prove autonomous operation)")
n = d.execute("select count(*) from engine_runs where trigger_source='timer' and status='COMPLETED'").fetchone()[0]
say(True, f"{n} completed scheduled runs on record")
for q, m in (("select count(*) from models", "models discovered"), ("select count(*) from eligibility_assessments", "eligibility assessments"),
             ("select count(*) from candidates", "candidates"), ("select count(*) from shadow_predictions", "shadow predictions"),
             ("select count(*) from incidents where resolved_ms is null", "unresolved incidents")):
    print(f"INFO  {m}: {d.execute(q).fetchone()[0]}")
act = d.execute("select count(*) from promotion_decisions where production_activation<>0").fetchone()[0]
good &= say(act == 0, "no production activation recorded anywhere")
sys.exit(0 if good else 1)
PY

if [ -f "$PUB/manifest.json" ]; then
  age=$(( ( $(date +%s) - $(stat -c %Y "$PUB/manifest.json") ) / 60 ))
  [ "$age" -le "$MAXAGE" ] && ok "dashboard snapshot fresh (${age} min old)" || no "dashboard snapshot is ${age} min old"
else no "no published snapshot"; fi

base="$ROOT/state/integrity-baseline.txt"
if [ -f "$base" ]; then
  cmp(){ k=$1; now=$2; was=$(grep "^$k=" "$base" | cut -d= -f2); [ "$was" = "$now" ] && ok "$k unchanged" || no "$k changed since the baseline"; }
  cmp crontab_sha "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp user_units_sha "$(ls -1 "$HOME_DIR/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp timers_sha "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^rehabilitation-engine' | sort | sha256sum | cut -d' ' -f1)"
  cmp window_sha "$(sha256sum "$HOME_DIR/jev-lab/verification/window.json" 2>/dev/null | cut -d' ' -f1)"
else warn "no integrity baseline (install not run here?)"; fi
exit "$bad"
