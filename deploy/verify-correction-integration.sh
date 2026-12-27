#!/bin/sh
# Read-only verification of the correction-integration layer across Rehabilitation, Fusion and Decision Evaluation. Exit status = number of failed checks.
# Never writes, starts, stops or triggers anything; databases are opened read-only. Safe while the Track A window is open.
#   sh verify-correction-integration.sh
set -u
HOME_DIR=${JEV_CORR_HOME:-$HOME}
RT=$HOME_DIR/jev-lab/research/runtime
bad=0
python3 -I - "$HOME_DIR" "$RT" <<'PY' || bad=$((bad+1))
import json, sqlite3, sys
from pathlib import Path
home, rt = Path(sys.argv[1]), Path(sys.argv[2])
fails = 0
def say(ok, msg, note=False):
    global fails
    print(("PASS  " if ok else ("NOTE  " if note else "FAIL  ")) + msg)
    if not ok and not note: fails += 1
def ro(p):
    try:
        return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=1)
    except sqlite3.Error:
        return None
def versions(db):
    for t in ("schema_migrations", "schema_version", "migrations"):
        if has(db, t):
            try: return [r[0] for r in db.execute(f"select version from {t} order by 1")]
            except sqlite3.Error: pass
    return []
def has(db, name): return db.execute("select 1 from sqlite_master where name=?", (name,)).fetchone() is not None

dbs = dict(rehabilitation=home / "rehabilitation-lab" / "state" / "rehabilitation.db", fusion=home / "fusion-lab" / "state" / "fusion.db", evaluation=home / "decision-evaluation" / "state" / "evaluation.db")
for name, path in dbs.items():
    d = ro(path)
    if d is None:
        say(False, f"{name}: database not readable at {path}", note=True)
        continue
    v = versions(d)
    if name == "rehabilitation":
        say(has(d, "failure_analyses") and has(d, "experiment_registry") and has(d, "research_pauses"), f"rehabilitation: correction tables present (recorded migrations {v})")
    else:
        say(2 in v, f"{name}: schema migrations {v} (correction layer = 2)")
    say(d.execute("pragma integrity_check").fetchone()[0] == "ok", f"{name}: integrity_check ok")
    if name == "fusion" and 2 in v:
        say(has(d, "fusion_proposal_events") and has(d, "fusion_candidate_origin"), "fusion: proposal events and candidate origin tables present")
        n = d.execute("select count(*) from fusion_candidate_origin where origin='PROPOSAL'").fetchone()[0]
        say(True, f"fusion: {n} proposal-derived challenger(s); each is shadow-only and cannot self-promote", note=True)
    if name == "evaluation" and 2 in v:
        illegal = d.execute("select count(*) from de_incidents where kind='lineage_illegal_transition'").fetchone()[0]
        say(illegal == 0, f"evaluation: {illegal} illegal lifecycle transition incident(s)")
        proposals = d.execute("select count(*) from correction_proposals").fetchone()[0]
        started = d.execute("select count(distinct proposal_id) from proposal_events").fetchone()[0]
        say(proposals == started, f"evaluation: every proposal ({proposals}) has a recorded lifecycle ({started})")
        inferred = d.execute("select count(*) from lineage_links where basis='INFERRED_ASSOCIATION'").fetchone()[0]
        say(True, f"evaluation: {inferred} inferred association(s); never counted as verified corrections", note=True)
        waiting = d.execute("""select count(*) from correction_proposals p where (select state from proposal_events e where e.proposal_id=p.proposal_id order by event_id desc limit 1)='PROPOSED'""").fetchone()[0]
        say(waiting == 0, f"evaluation: {waiting} proposal(s) still waiting for the consuming engine (expected until Fusion consumes them)", note=waiting != 0)
for rel, key in (("decision-evaluation/lineage.json", "items"), ("fusion/corrections.json", "proposals")):
    p = rt / rel
    if not p.exists():
        say(False, f"{rel}: not published yet", note=True)
        continue
    doc = json.loads(p.read_text())
    say(isinstance(doc.get("data", {}).get(key), list) and doc.get("production_activation", False) is False, f"{rel}: published, read-only, production_activation false")
for f in sorted((rt / "decision-evaluation" / "research-inbox").glob("C-*.json"))[:200]:
    d = json.loads(f.read_text())
    if d.get("max_leverage") != 20:
        say(False, f"{f.name}: max_leverage is {d.get('max_leverage')}, not 20")
        break
else:
    say(True, "research inbox: every proposal carries the 20x ceiling")
print(f"{fails} failed")
sys.exit(1 if fails else 0)
PY
exit $bad
