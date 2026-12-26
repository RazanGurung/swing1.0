#!/bin/sh
# Read-only post-install verification. Exit status is the number of failed checks. Never starts, stops or triggers anything.
#   sh verify-fusion-engine.sh [--max-age-min 280]
# Labels only change when a 4h candle closes and the observer runs three times after each close, so "fresh" means within one candle plus margin (default 280 min).
set -u
HOME_DIR=${FUSION_HOME:-$HOME}
ROOT=${FUSION_ROOT:-$HOME_DIR/fusion-lab}
PUB=$HOME_DIR/jev-lab/research/runtime/fusion
MAXAGE=280; [ "${1:-}" = "--max-age-min" ] && MAXAGE=${2:-280}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
bad=0
ok(){ printf 'PASS  %s\n' "$*"; }
no(){ printf 'FAIL  %s\n' "$*"; bad=$((bad+1)); }
warn(){ printf 'NOTE  %s\n' "$*"; }

[ -L "$ROOT/current" ] && ok "release linked: $(basename "$(readlink "$ROOT/current")")" || no "no current release"
for u in fusion-engine-observer fusion-engine-positions fusion-engine-analysis fusion-engine-evaluator; do
  if systemctl --user is-active --quiet "$u.timer"; then ok "$u timer active ($(systemctl --user is-enabled "$u.timer" 2>/dev/null || echo transient))"; else no "$u.timer not active"; fi
  slice=$(systemctl --user show "$u.service" -p Slice --value 2>/dev/null || true)
  [ "$slice" = jevlabs.slice ] && ok "$u runs in jevlabs.slice" || no "$u is not in jevlabs.slice (is '${slice:-unknown}')"
  exec_line=$(systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null || true)
  case "$exec_line" in *jev-capacity/guard*) ok "$u starts through the shared guard";; *) no "$u does not start through ~/jev-capacity/guard";; esac
done
for u in fusion-engine-analysis fusion-engine-evaluator; do
  systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null | grep -q 'guard heavy' && ok "$u participates in the shared heavy lock" || no "$u is not a 'guard heavy' job"
done
for u in fusion-engine-observer fusion-engine-positions; do
  systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null | grep -q 'guard light' && ok "$u is a light job (independent of heavy training)" || no "$u is not a 'guard light' job"
done
if systemctl --user is-enabled --quiet fusion-engine-observer.timer 2>/dev/null; then ok "starts automatically after boot (enabled)"; else warn "transient timers: will NOT restart after a reboot (install persistent units after the Track A window)"; fi

python3 -I - "$ROOT/state/fusion.db" "$ROOT/state/evaluator.db" "$MAXAGE" <<'PY' || bad=$((bad+1))
import sqlite3, sys, time
p, ep, maxage = sys.argv[1], sys.argv[2], int(sys.argv[3])
def say(ok, m): print(("PASS  " if ok else "FAIL  ") + m); return ok
try:
    d = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=1)
except sqlite3.Error as e:
    say(False, f"database not readable: {e}")
    sys.exit(1)
good = True
good &= say(d.execute("pragma integrity_check").fetchone()[0] == "ok", "database integrity_check ok")
good &= say(d.execute("pragma foreign_key_check").fetchall() == [], "foreign keys consistent")
for t in ("fusion_decisions", "fusion_position_results", "fusion_ledger_events", "fusion_policies"):
    good &= say(d.execute("select count(*) from sqlite_master where type='trigger' and name=?", (t + "_no_update",)).fetchone()[0] == 1, f"{t} immutability trigger present")
now = int(time.time() * 1000)
limits = dict(observer=maxage, positions=45, analysis=190, evaluator=190)
for lane, limit in limits.items():
    last = d.execute("select started_ms,status from engine_runs where trigger_source='timer' and mode=? order by run_id desc limit 1", (lane,)).fetchone()
    if last:
        age = (now - last[0]) / 60000
        good &= say(age <= limit and last[1] in ("COMPLETED", "DEFERRED"), f"last scheduled {lane} run {age:.0f} min ago, status {last[1]}")
    else:
        good &= say(False, f"no timer-triggered {lane} run recorded yet (a manual test does not prove autonomous operation)")
    print(f"INFO  {d.execute('select count(*) from engine_runs where trigger_source=? and mode=? and status=?', ('timer', lane, 'COMPLETED')).fetchone()[0]} completed scheduled {lane} runs on record")
over = d.execute("select (select count(*) from fusion_decisions where leverage>20 or leverage<0) + (select count(*) from fusion_positions where leverage>20 or leverage<1) + (select count(*) from fusion_alternatives where leverage>20)").fetchone()[0]
good &= say(over == 0, "no decision, position or alternative exceeds the 20x ceiling")
dup = d.execute("select count(*) from (select position_id,kind from fusion_ledger_events group by 1,2 having count(*)>1)").fetchone()[0]
good &= say(dup == 0, "no position is settled twice")
unpaired = d.execute("select count(*) from fusion_ledger_events r where kind='RESERVE_MARGIN' and exists(select 1 from fusion_position_results x where x.position_id=r.position_id and x.status!='UNRESOLVED') and not exists(select 1 from fusion_ledger_events b where b.position_id=r.position_id and b.kind='BOOK_PNL')").fetchone()[0]
good &= say(unpaired == 0, "every settled position booked its result")
for q, m in (("select count(*) from fusion_decisions where provenance='PROSPECTIVE_SHADOW'", "prospective decisions"), ("select count(*) from fusion_decisions where action='TRADE'", "TRADE decisions"),
             ("select count(*) from fusion_decisions where action='NO_TRADE'", "NO_TRADE decisions"), ("select count(*) from fusion_position_results", "settled paper positions"),
             ("select count(*) from fusion_mistakes", "mistakes recorded"), ("select count(*) from fusion_candidates", "challenger candidates"),
             ("select count(*) from fusion_incidents where klass='INFRASTRUCTURE'", "infrastructure incidents (read them)")):
    print(f"INFO  {m}: {d.execute(q).fetchone()[0]}")
frozen = d.execute("select count(*) from fusion_policy_events where policy_id='frozen_baseline@1' and event not in ('ACTIVE')").fetchone()[0]
good &= say(frozen == 0, "the frozen baseline policy has never been retired, rejected or replaced")
try:
    e = sqlite3.connect(f"file:{ep}?mode=ro", uri=True, timeout=1)
    n = e.execute("select count(*) from ev_runs").fetchone()[0]
    good &= say(n > 0, f"the independent evaluator has run {n} time(s)")
except sqlite3.Error:
    good &= say(False, "evaluator database not readable yet")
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
files = man["data"]["files"]
for name in files:
    doc = json.loads((pub / name).read_bytes())
    if doc["generated_at"] != gen or doc["snapshot_id"] != man["snapshot_id"]:
        good &= say(False, f"{name} belongs to a different publication than the manifest")
    if doc.get("production_activation") is not False or doc.get("mode") != "AUTONOMOUS_PAPER_ONLY" or "NO REAL FUNDS" not in doc.get("banner", ""):
        good &= say(False, f"{name} lacks the paper-only declaration")
good &= say(True, f"{len(files)} snapshot files, all from the manifest's publication, all declared paper-only" if good else "snapshot consistency problem above")
st = json.loads((pub / "status.json").read_text())["data"]
good &= say(st["absolute_leverage_ceiling"] == 20 and st["real_funds"] is False and st["control_over_central"] is False, "status declares the 20x ceiling, no real funds and no control over Central")
good &= say(st["engine"]["simulation_available"], "the shared simulation library and Central's pinned mechanics are available")
rec = json.loads((pub / "health.json").read_text())["data"]["reconciliation"]
good &= say(all(r["ok"] for r in rec.values()), f"the ledgers of all {len(rec)} portfolios reconcile from their events")
sys.exit(0 if good else 1)
PY
else no "no published snapshot"; fi

base="$ROOT/state/integrity-baseline.txt"
if [ -f "$base" ]; then
  cmp(){ k=$1; now=$2; was=$(grep "^$k=" "$base" | cut -d= -f2); [ "$was" = "$now" ] && ok "$k unchanged" || no "$k changed since the baseline"; }
  cmp crontab_sha "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp user_units_sha "$(ls -1 "$HOME_DIR/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp timers_sha "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^fusion-engine-' | sort | sha256sum | cut -d' ' -f1)"
  cmp window_sha "$(sha256sum "$HOME_DIR/jev-lab/verification/window.json" 2>/dev/null | cut -d' ' -f1)"
else warn "no integrity baseline (install not run here?)"; fi
exit "$bad"
