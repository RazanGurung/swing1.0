#!/bin/sh
# Read-only post-install verification. Exit status is the number of failed checks. Never starts, stops or triggers anything.
#   sh verify-execution-engine.sh [--max-age-min 15]
set -u
HOME_DIR=${EXECUTION_HOME:-$HOME}
ROOT=${EXECUTION_ROOT:-$HOME_DIR/execution-lab}
PUB=$HOME_DIR/jev-lab/research/runtime/execution-intelligence
MAXAGE=15; [ "${1:-}" = "--max-age-min" ] && MAXAGE=${2:-15}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
bad=0
ok(){ printf 'PASS  %s\n' "$*"; }
no(){ printf 'FAIL  %s\n' "$*"; bad=$((bad+1)); }
warn(){ printf 'NOTE  %s\n' "$*"; }

[ -L "$ROOT/current" ] && ok "release linked: $(basename "$(readlink "$ROOT/current")")" || no "no current release"
for u in execution-engine-observer execution-engine-analysis; do
  if systemctl --user is-active --quiet "$u.timer"; then ok "$u timer active ($(systemctl --user is-enabled "$u.timer" 2>/dev/null || echo transient))"; else no "$u.timer not active"; fi
  slice=$(systemctl --user show "$u.service" -p Slice --value 2>/dev/null || true)
  [ "$slice" = jevlabs.slice ] && ok "$u runs in jevlabs.slice" || no "$u is not in jevlabs.slice (is '${slice:-unknown}')"
  exec_line=$(systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null || true)
  case "$exec_line" in *jev-capacity/guard*) ok "$u starts through the shared guard";; *) no "$u does not start through ~/jev-capacity/guard";; esac
done
systemctl --user show execution-engine-analysis.service -p ExecStart --value 2>/dev/null | grep -q 'guard heavy' && ok "analysis participates in the shared heavy lock" || no "analysis is not a 'guard heavy' job"
systemctl --user show execution-engine-observer.service -p ExecStart --value 2>/dev/null | grep -q 'guard light' && ok "observer is a light job (independent of heavy training)" || no "observer is not a 'guard light' job"
if systemctl --user is-enabled --quiet execution-engine-observer.timer 2>/dev/null; then ok "starts automatically after boot (enabled)"; else warn "transient timers: will NOT restart after a reboot (install persistent units after the Track A window)"; fi

python3 -I - "$ROOT/state/execution.db" "$MAXAGE" <<'PY' || bad=$((bad+1))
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
for lane, limit in (("light", maxage), ("heavy", 90)):
    last = d.execute("select started_ms,status,trigger_source from engine_runs where trigger_source='timer' and mode=? order by run_id desc limit 1", (lane,)).fetchone()
    if last:
        age = (now - last[0]) / 60000
        good &= say(age <= limit and last[1] in ("COMPLETED", "DEFERRED"), f"last scheduled {lane} run {age:.1f} min ago, status {last[1]}")
    else:
        good &= say(False, f"no timer-triggered {lane} run recorded yet (a manual test does not prove autonomous operation; a guard DEFER also leaves no run)")
    n = d.execute("select count(*) from engine_runs where trigger_source='timer' and mode=? and status='COMPLETED'", (lane,)).fetchone()[0]
    say(True, f"{n} completed scheduled {lane} runs on record")
for q, m in (("select count(*) from exec_policies", "policies registered"), ("select count(*) from opportunities", "Central opportunities observed"),
             ("select count(*) from execution_decisions", "shadow decisions"), ("select count(*) from simulations where status in ('SETTLED','LIQUIDATED','NOT_FILLED')", "simulations resolved"),
             ("select count(*) from simulations where status='UNRESOLVED'", "simulations unresolved (kept unresolved, never zero)"),
             ("select count(*) from reconciliations where classification not in ('EXACT_REPLAY','WITHIN_ROUNDING_TOLERANCE')", "reconciliation mismatches against Central's ledger"),
             ("select count(*) from statistical_reviews", "completed independent reviews"), ("select count(*) from incidents where resolved_ms is null", "unresolved incidents")):
    print(f"INFO  {m}: {d.execute(q).fetchone()[0]}")
bad_t = d.execute("select count(*) from execution_decisions d join opportunities o on o.asset=d.asset and o.start_ms=d.start_ms where o.provenance='PROSPECTIVE' and d.registered_ms > o.entry_at_ms + 900000").fetchone()[0]
good &= say(bad_t == 0, "every decision on a PROSPECTIVE opportunity was registered within 15 minutes of Central's entry, before any outcome existed")
over = d.execute("select count(*) from execution_decisions where leverage > 20 or leverage < 0 or notional_usd > margin_usd * 20 + 0.000001").fetchone()[0]
good &= say(over == 0, "no stored decision exceeds the absolute 20x leverage ceiling")
over = d.execute("select count(*) from simulations where leverage > 20 or leverage < 0").fetchone()[0]
good &= say(over == 0, "no stored simulation exceeds the absolute 20x leverage ceiling")
zero = d.execute("select count(*) from simulations where status='UNRESOLVED' and net_pnl_usd is not null").fetchone()[0]
good &= say(zero == 0, "no unresolved simulation carries a fabricated result")
live = d.execute("select count(*) from integration_exports where production_activation<>0").fetchone()[0]
good &= say(live == 0, "no integration export enables production")
act = d.execute("select count(*) from promotion_decisions where production_activation<>0 or level=3").fetchone()[0]
good &= say(act == 0, "no production activation and no level-3 promotion recorded anywhere")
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
  cmp timers_sha "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^execution-engine-' | sort | sha256sum | cut -d' ' -f1)"
  cmp window_sha "$(sha256sum "$HOME_DIR/jev-lab/verification/window.json" 2>/dev/null | cut -d' ' -f1)"
else warn "no integrity baseline (install not run here?)"; fi
exit "$bad"
