#!/bin/sh
# Read-only post-install verification. Exit status is the number of failed checks. Never starts, stops or triggers anything.
#   sh verify-decision-evaluation.sh [--max-age-min 280]
# The evaluate job runs every 30 minutes; the default freshness limit (280 min) tolerates a long settlement lag without hiding a stopped engine.
set -u
HOME_DIR=${DEEVAL_HOME:-$HOME}
ROOT=${DEEVAL_ROOT:-$HOME_DIR/decision-evaluation}
PUB=$HOME_DIR/jev-lab/research/runtime/decision-evaluation
MAXAGE=280; [ "${1:-}" = "--max-age-min" ] && MAXAGE=${2:-280}
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
export DBUS_SESSION_BUS_ADDRESS=${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}
bad=0
ok(){ printf 'PASS  %s\n' "$*"; }
no(){ printf 'FAIL  %s\n' "$*"; bad=$((bad+1)); }
warn(){ printf 'NOTE  %s\n' "$*"; }

[ -L "$ROOT/current" ] && ok "release linked: $(basename "$(readlink "$ROOT/current")")" || no "no current release"
for u in decision-evaluation-evaluate decision-evaluation-learn; do
  if systemctl --user is-active --quiet "$u.timer"; then ok "$u timer active ($(systemctl --user is-enabled "$u.timer" 2>/dev/null || echo transient))"; else no "$u.timer not active"; fi
  slice=$(systemctl --user show "$u.service" -p Slice --value 2>/dev/null || true)
  [ "$slice" = jevlabs.slice ] && ok "$u runs in jevlabs.slice" || no "$u is not in jevlabs.slice (is '${slice:-unknown}')"
  exec_line=$(systemctl --user show "$u.service" -p ExecStart --value 2>/dev/null || true)
  case "$exec_line" in *jev-capacity/guard*) ok "$u starts through the shared guard";; *) no "$u does not start through ~/jev-capacity/guard";; esac
done
systemctl --user show decision-evaluation-learn.service -p ExecStart --value 2>/dev/null | grep -q 'guard heavy' && ok "decision-evaluation-learn participates in the shared heavy lock" || no "decision-evaluation-learn is not a 'guard heavy' job"
systemctl --user show decision-evaluation-evaluate.service -p ExecStart --value 2>/dev/null | grep -q 'guard light' && ok "decision-evaluation-evaluate is a light job (independent of heavy training)" || no "decision-evaluation-evaluate is not a 'guard light' job"
if systemctl --user is-enabled --quiet decision-evaluation-evaluate.timer 2>/dev/null; then ok "starts automatically after boot (enabled)"; else warn "transient timers: will NOT restart after a reboot (install persistent units after the Track A window)"; fi

python3 -I - "$ROOT/state/evaluation.db" "$MAXAGE" <<'PY' || bad=$((bad+1))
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
for t in ("decision_reviews", "decision_evaluations", "abstention_conditions", "outcome_links", "pattern_events", "improvement_events"):
    good &= say(d.execute("select count(*) from sqlite_master where type='trigger' and name like ?", (t + "%",)).fetchone()[0] >= 1, f"{t} immutability trigger present")
now = int(time.time() * 1000)
limits = dict(evaluate=maxage, learn=60 * 8)
for lane, limit in limits.items():
    last = d.execute("select started_ms,status from de_runs where trigger_source='timer' and mode=? order by run_id desc limit 1", (lane,)).fetchone()
    if last:
        age = (now - last[0]) / 60000
        good &= say(age <= limit and last[1] in ("COMPLETED", "DEFERRED"), f"last scheduled {lane} run {age:.0f} min ago, status {last[1]}")
    else:
        good &= say(False, f"no timer-triggered {lane} run recorded yet (a manual test does not prove autonomous operation)")
    print(f"INFO  {d.execute('select count(*) from de_runs where trigger_source=? and mode=? and status=?', ('timer', lane, 'COMPLETED')).fetchone()[0]} completed scheduled {lane} runs on record")
over = d.execute("select count(*) from decision_reviews where leverage>20 or leverage<0").fetchone()[0]
good &= say(over == 0, "no reviewed decision exceeds the 20x ceiling")
total = d.execute("select count(*) from decision_reviews").fetchone()[0]
stat = d.execute("select count(*) from review_status").fetchone()[0]
good &= say(total == stat, f"every decision review has exactly one status row ({total} reviews, {stat} statuses): nothing disappears silently")
noreason = d.execute("select count(*) from review_status where status in ('UNRESOLVED','EXCLUDED_WITH_REASON') and (reason is null or reason='')").fetchone()[0]
good &= say(noreason == 0, "every unresolved or excluded decision states its reason")
for q, m in (("select count(*) from decision_reviews", "decisions registered"), ("select count(*) from decision_evaluations", "evaluation revisions recorded"),
             ("select count(*) from review_status where status='EVALUATED'", "evaluated"), ("select count(*) from review_status where status='PARTIALLY_EVALUATED'", "partially evaluated"),
             ("select count(*) from review_status where status='UNRESOLVED'", "unresolved"), ("select count(*) from patterns", "patterns recorded"),
             ("select count(*) from research_questions", "research questions"), ("select count(*) from correction_proposals", "proposals (none was submitted to any engine)"),
             ("select count(*) from de_incidents where klass='INTEGRITY'", "integrity incidents (must be 0)"), ("select count(*) from de_incidents", "incidents in total (read them)")):
    try:
        print(f"INFO  {m}: {d.execute(q).fetchone()[0]}")
    except sqlite3.Error as e:
        print(f"INFO  {m}: unavailable ({e})")
good &= say(d.execute("select count(*) from de_incidents where klass='INTEGRITY'").fetchone()[0] == 0, "no registered decision differs from its source")
meta = dict(d.execute("select key,value from de_meta").fetchall())
good &= say("protocol_sha" in meta or d.execute("select count(*) from de_protocols").fetchone()[0] == 1, "exactly one frozen evaluation protocol is recorded")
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
    if doc.get("production_activation") is not False or doc.get("mode") != "READ_ONLY_EVALUATION" or "MAXIMUM LEVERAGE 20x" not in doc.get("banner", ""):
        good &= say(False, f"{name} lacks the read-only declaration")
good &= say(True, f"{len(names)} snapshot files, all from the manifest's publication, all declared read-only evaluation" if good else "snapshot consistency problem above")
summ = json.loads((pub / "summary.json").read_text())["data"]
good &= say(summ["max_leverage"] == 20, "summary declares the 20x ceiling")
hl = json.loads((pub / "health.json").read_text())["data"]["health"]
say(True, f"evaluation health: {hl['state']} ({hl['explanation']})")
good &= say(hl["state"] not in ("FAILED",), "evaluation health is not FAILED (DEGRADED and WATCH are reported above and must be read)")
sys.exit(0 if good else 1)
PY
else no "no published snapshot"; fi

base="$ROOT/state/integrity-baseline.txt"
if [ -f "$base" ]; then
  cmp(){ k=$1; now=$2; was=$(grep "^$k=" "$base" | cut -d= -f2); [ "$was" = "$now" ] && ok "$k unchanged" || no "$k changed since the baseline"; }
  cmp crontab_sha "$(crontab -l 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp user_units_sha "$(ls -1 "$HOME_DIR/.config/systemd/user" 2>/dev/null | sha256sum | cut -d' ' -f1)"
  cmp timers_sha "$(systemctl --user list-timers --all --no-legend 2>/dev/null | awk '{print $NF}' | grep -v '^decision-evaluation-' | sort | sha256sum | cut -d' ' -f1)"
  cmp window_sha "$(sha256sum "$HOME_DIR/jev-lab/verification/window.json" 2>/dev/null | cut -d' ' -f1)"
else warn "no integrity baseline (install not run here?)"; fi
exit "$bad"
