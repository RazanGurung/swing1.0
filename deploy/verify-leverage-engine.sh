#!/bin/sh
# Read-only post-install verification. Exit status is the number of failed checks. Never starts, stops or triggers anything.
#   sh verify-leverage-engine.sh [--max-age-min 280]
# Labels only change when a 4h candle closes and the observer runs three times after each close, so "fresh" means within one candle plus margin (default 280 min).
set -u
HOME_DIR=${LEVERAGE_HOME:-$HOME}
ROOT=${LEVERAGE_ROOT:-$HOME_DIR/leverage-lab}
PUB=$HOME_DIR/jev-lab/research/runtime/leverage-intelligence
MAXAGE=280; [ "${1:-}" = "--max-age-min" ] && MAXAGE=${2:-280}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
bad=0
ok(){ printf 'PASS  %s\n' "$*"; }
no(){ printf 'FAIL  %s\n' "$*"; bad=$((bad+1)); }
warn(){ printf 'NOTE  %s\n' "$*"; }

[ -L "$ROOT/current" ] && ok "release linked: $(basename "$(readlink "$ROOT/current")")" || no "no current release"
for u in leverage-engine-observer leverage-engine-settlement leverage-engine-learning leverage-engine-evaluator; do
  if systemctl --user is-active --quiet "$u.timer"; then ok "$u timer active ($(systemctl --user is-enabled "$u.timer" 2>/dev/null || echo transient))"; else no "$u.timer not active"; fi
  slice=$(systemctl --user show "$u.service" -p Slice --value 2>/dev/null || true)
  [ "$slice" = jevlabs.slice ] && ok "$u runs in jevlabs.slice" || no "$u is not in jevlabs.slice (is '${slice:-unknown}')"
  exec_line=$(systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null || true)
  case "$exec_line" in *jev-capacity/guard*) ok "$u starts through the shared guard";; *) no "$u does not start through ~/jev-capacity/guard";; esac
done
for u in leverage-engine-learning leverage-engine-evaluator; do
  systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null | grep -q 'guard heavy' && ok "$u participates in the shared heavy lock" || no "$u is not a 'guard heavy' job"
done
for u in leverage-engine-observer leverage-engine-settlement; do
  systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null | grep -q 'guard light' && ok "$u is a light job (independent of heavy training)" || no "$u is not a 'guard light' job"
done
if systemctl --user is-enabled --quiet leverage-engine-observer.timer 2>/dev/null; then ok "starts automatically after boot (enabled)"; else warn "transient timers: will NOT restart after a reboot (install persistent units after the Track A window)"; fi

python3 -I - "$ROOT/state/leverage.db" "$MAXAGE" <<'PY' || bad=$((bad+1))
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
for t in ("leverage_opportunities", "leverage_scenario_specs", "leverage_scenario_results", "leverage_positions", "leverage_ledger", "leverage_evaluations"):
    good &= say(d.execute("select count(*) from sqlite_master where type='trigger' and name=?", (t + "_no_update",)).fetchone()[0] == 1, f"{t} immutability trigger present")
now = int(time.time() * 1000)
limits = dict(observer=maxage, settlement=45, learning=250, evaluator=250)
for lane, limit in limits.items():
    last = d.execute("select started_ms,status from leverage_engine_runs where trigger_source='timer' and mode=? order by run_id desc limit 1", (lane,)).fetchone()
    if last:
        age = (now - last[0]) / 60000
        good &= say(age <= limit and last[1] in ("COMPLETED", "DEFERRED"), f"last scheduled {lane} run {age:.0f} min ago, status {last[1]}")
    else:
        good &= say(False, f"no timer-triggered {lane} run recorded yet (a manual test does not prove autonomous operation)")
    print(f"INFO  {d.execute('select count(*) from leverage_engine_runs where trigger_source=? and mode=? and status=?', ('timer', lane, 'COMPLETED')).fetchone()[0]} completed scheduled {lane} runs on record")
over = d.execute("select (select count(*) from leverage_scenario_specs where leverage>20 or leverage<0) + (select count(*) from leverage_positions where leverage>20 or leverage<1)").fetchone()[0]
good &= say(over == 0, "no scenario or position exceeds the 20x ceiling")
dup = d.execute("select count(*) from (select portfolio_id,opportunity_id,kind from leverage_ledger group by 1,2,3 having count(*)>1)").fetchone()[0]
good &= say(dup == 0, "no position is settled twice")
miss = d.execute("select count(*) from leverage_scenario_results where evidence in ('CONFIRMED_SIMULATION','POSITION_SPECIFIC_ESTIMATE') and net_pnl_usd is null").fetchone()[0]
good &= say(miss == 0, "no settled scenario lacks a recorded result (missing evidence is never silently zero)")
for q, m in (("select count(*) from leverage_opportunities", "opportunities registered"), ("select count(*) from leverage_scenario_specs", "scenarios registered"),
             ("select count(*) from leverage_scenario_results", "scenario results recorded"), ("select count(*) from leverage_settlement_queue", "scenarios still queued"),
             ("select count(*) from leverage_portfolios", "isolated portfolios"), ("select count(*) from leverage_mistakes", "mistakes recorded"),
             ("select count(*) from leverage_challengers", "challenger candidates"), ("select count(*) from leverage_promotions", "promotions"), ("select count(*) from leverage_rollbacks", "rollbacks"),
             ("select count(*) from leverage_incidents where klass='INFRASTRUCTURE'", "infrastructure incidents (read them)")):
    try:
        print(f"INFO  {m}: {d.execute(q).fetchone()[0]}")
    except sqlite3.Error as e:
        print(f"INFO  {m}: unavailable ({e})")
n = d.execute("select count(*) from leverage_evaluations").fetchone()[0]
good &= say(n > 0, f"the independent evaluator has recorded {n} comparison(s)")
fz = d.execute("select count(*) from leverage_portfolios where kind='FROZEN_CHAMPION'").fetchone()[0]
good &= say(fz == 1, "exactly one frozen champion portfolio exists")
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
names = man["files"]
for name in names:
    doc = json.loads((pub / (name if name.endswith(".json") else name + ".json")).read_bytes())
    if doc["generated_at"] != gen or doc["snapshot_id"] != man["snapshot_id"]:
        good &= say(False, f"{name} belongs to a different publication than the manifest")
    if doc.get("production_activation") is not False or doc.get("mode") != "ISOLATED_RESEARCH_ONLY" or "MAXIMUM LEVERAGE 20x" not in doc.get("banner", ""):
        good &= say(False, f"{name} lacks the isolated-research declaration")
good &= say(True, f"{len(names)} snapshot files, all from the manifest's publication, all declared isolated research only" if good else "snapshot consistency problem above")
summ = json.loads((pub / "summary.json").read_text())["data"]
good &= say(summ["max_leverage"] == 20 and summ["leverage_range"] == [1, 20], "summary declares the 20x ceiling and the 1x..20x range")
hl = json.loads((pub / "health.json").read_text())["data"]
good &= say(hl["simulation_available"], "the shared simulation library and Central's pinned mechanics are available")
if (pub / "portfolios.json").exists():
    items = json.loads((pub / "portfolios.json").read_text())["data"]["items"]
    good &= say(all(i["reconciliation"]["ok"] for i in items), f"the ledgers of all {len(items)} portfolios reconcile from their events")
sys.exit(0 if good else 1)
PY
else no "no published snapshot"; fi

base="$ROOT/state/integrity-baseline.txt"
if [ -f "$base" ]; then
  cmp(){ k=$1; now=$2; was=$(grep "^$k=" "$base" | cut -d= -f2); [ "$was" = "$now" ] && ok "$k unchanged" || no "$k changed since the baseline"; }
  cmp crontab_sha "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp user_units_sha "$(ls -1 "$HOME_DIR/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp timers_sha "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^leverage-engine-' | sort | sha256sum | cut -d' ' -f1)"
  cmp window_sha "$(sha256sum "$HOME_DIR/jev-lab/verification/window.json" 2>/dev/null | cut -d' ' -f1)"
else warn "no integrity baseline (install not run here?)"; fi
exit "$bad"
