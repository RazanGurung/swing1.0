"""Read-only source adapters for the analytical model registry.

Hard rules (enforced here, tested in tests/):
  * SQLite is opened with mode=ro + PRAGMA query_only, one short transaction, bounded LIMITs, no WAL copying.
  * Nothing under the Track A verification directory is read.
  * The validation adapter exposes coverage only. It never reads history.jsonl, first_observations.csv,
    first.csv or matched.jsonl, and returns performance fields only from validation_local/final/report.json.
  * Nothing is written to any source directory.
"""
import json
import re
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

BAR = 4 * 3600 * 1000
MAX_ROWS = dict(versions=400, forecasts=3000, outcomes=3000, runs=600)


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def age_seconds(ts_iso, now):
    if not ts_iso:
        return None
    try:
        return max(0.0, (now - parse_iso(ts_iso)).total_seconds())
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- ML engine

def read_ml_db(db_path):
    """Bounded read-only snapshot of the engine database. Returns None when unreadable."""
    p = Path(db_path)
    if not p.exists():
        return None
    out = {}
    try:
        with closing(sqlite3.connect(f"{p.resolve().as_uri()}?mode=ro", uri=True, timeout=0.5)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            out["versions"] = [dict(a=a, v=v, created=c, body=json.loads(b)) for a, v, c, b in db.execute(
                "SELECT a,v,created,body FROM versions ORDER BY created DESC LIMIT ?", (MAX_ROWS["versions"],))][::-1]
            out["forecasts"] = [dict(a=a, i=i, v=v, issued=s, choice=c, p=json.loads(pp)) for a, i, v, s, c, pp in db.execute(
                "SELECT a,i,v,issued,choice,p FROM forecasts ORDER BY i DESC LIMIT ?", (MAX_ROWS["forecasts"],))][::-1]
            out["outcomes"] = [dict(a=a, i=i, y=y, loss=json.loads(l)) for a, i, y, l in db.execute(
                "SELECT a,i,y,loss FROM outcomes ORDER BY i DESC LIMIT ?", (MAX_ROWS["outcomes"],))][::-1]
            out["runs"] = [dict(at=at, report=json.loads(r)) for at, r in db.execute(
                "SELECT at,report FROM runs ORDER BY at DESC LIMIT ?", (MAX_ROWS["runs"],))][::-1]
            out["totals"] = dict(
                forecasts=db.execute("SELECT count(*) FROM forecasts").fetchone()[0],
                outcomes=db.execute("SELECT count(*) FROM outcomes").fetchone()[0],
                versions=db.execute("SELECT count(*) FROM versions").fetchone()[0],
                runs=db.execute("SELECT count(*) FROM runs").fetchone()[0])
            db.execute("ROLLBACK")
    except (sqlite3.Error, ValueError):
        return None
    return out


def parse_cron_slots(text):
    """Parse 'm h * * *' lines that invoke the engine launcher. Returns [(minutes, hours)]."""
    slots = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "ml/launch.sh" not in line:
            continue
        f = line.split()
        if len(f) < 6 or f[2:5] != ["*", "*", "*"]:
            continue
        def field(x, hi):
            return list(range(hi)) if x == "*" else sorted({int(v) for v in x.split(",")})
        try:
            slots.append((field(f[0], 60), field(f[1], 24)))
        except ValueError:
            continue
    return slots


def next_cron_fire(slots, now):
    if not slots:
        return None
    t = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(8 * 24 * 60):
        if any(t.minute in m and t.hour in h for m, h in slots):
            return t
        t += timedelta(minutes=1)
    return None


def read_cron(ml_root):
    try:
        r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0 and "ml/launch.sh" in r.stdout:
            return r.stdout, "crontab -l"
    except (OSError, subprocess.SubprocessError):
        pass
    p = Path(ml_root) / "ml" / "crontab"
    try:
        return p.read_text(), "ml/crontab (reference copy)"
    except OSError:
        return None, None


def read_journal(unit="trackb-ml-cycle.service", limit=600):
    """Attempt history from the user journal. Read-only; returns state 'unavailable' on any problem."""
    try:
        r = subprocess.run(["journalctl", "--user", "-u", unit, "-o", "json", "--no-pager", "-n", str(limit)],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return {"state": "unavailable"}
    if r.returncode != 0:
        return {"state": "unavailable"}
    started, failures, last_line = [], [], None
    for line in r.stdout.splitlines():
        try:
            e = json.loads(line)
            ts = int(e["__REALTIME_TIMESTAMP"]) // 1000
            msg = e.get("MESSAGE", "")
            if isinstance(msg, list):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        if msg.startswith("Started "):
            started.append(ts)
        elif "Failed with result" in msg or re.search(r"Main process exited, code=\w+, status=(?!0/)", msg):
            failures.append(dict(at=iso(ts), message=msg[:200]))
        last_line = ts
    return {"state": "ok" if started else "empty", "attempts_in_window": len(started),
            "last_attempt_at": iso(started[-1]) if started else None,
            "first_attempt_in_window": iso(started[0]) if started else None,
            "failures": failures[-20:], "failure_count": len(failures)}


def ml_engine(root, now, with_journal=True):
    root = Path(root)
    status = read_json(root / "state" / "status.json")
    design = read_json(root / "ml" / "design.json")
    db = read_ml_db(root / "state" / "research.sqlite")
    cron_text, cron_src = read_cron(root)
    slots = parse_cron_slots(cron_text)
    return dict(status=status, design=design, db=db, cron_source=cron_src,
                next_fire=next_cron_fire(slots, now), schedule=[dict(minutes=m, hours=h) for m, h in slots],
                journal=read_journal() if with_journal else {"state": "unavailable"})


# ---------------------------------------------------------------- independent validation

COVERAGE_KEYS = ("asof", "status", "due", "pairs", "block_counts", "first_issue", "last_deadline", "missing",
                 "health", "revisions_ignored", "promotion", "model_sha256", "input_sha256", "source_sha256", "code", "message")
FINAL_KEYS = ("status", "interval95", "delta", "offsets", "negative_blocks", "assets", "pairs", "block_counts",
              "first_issue", "last_deadline", "model_sha256", "asof")
SAFE_PRELIMINARY = {"waiting", "insufficient coverage", "error"}


def validation(root, now):
    """Coverage and identity only, until validation_local/final/report.json officially exists."""
    root = Path(root)
    vdir = root / "validation_local"
    status = read_json(vdir / "status.json")
    locked = read_json(root / "locked_move.json")
    protocol = read_json(root / "holdout_protocol.json")
    final_doc = read_json(vdir / "final" / "report.json")
    out = dict(status=None, locked=None, protocol=protocol, final=None, final_present=final_doc is not None)
    if isinstance(status, dict):
        st = {k: status[k] for k in COVERAGE_KEYS if k in status}
        # A preliminary file must never smuggle result fields or a pass/fail verdict into the dashboard.
        if st.get("status") not in SAFE_PRELIMINARY and final_doc is None:
            st["status"] = "sealed"
        out["status"] = st
    if isinstance(locked, dict):
        out["locked"] = dict(snapshot=locked.get("snapshot"), assets={
            a: {k: v.get(k) for k in ("cutoff", "n", "threshold", "rate")} for a, v in (locked.get("assets") or {}).items()})
    if isinstance(final_doc, dict):
        out["final"] = {k: final_doc[k] for k in FINAL_KEYS if k in final_doc}
    return out


# ---------------------------------------------------------------- market structure engine (read-only)

def structure_engine(root, now):
    """Engine-authored registry.json plus bounded read-only SQLite reads of versions/forecasts/scores."""
    root = Path(root)
    reg = read_json(root / "state" / "registry.json")
    health = read_json(root / "state" / "health.json")
    db_path = root / "state" / "structure.sqlite"
    out = dict(registry=reg, health=health, versions=[], forecasts=[], scores=[], totals={})
    if not db_path.exists():
        return out
    try:
        with closing(sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=0.5)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            out["versions"] = [dict(id=i, v=v, created=c, fit=json.loads(f)) for i, v, c, f in db.execute(
                "SELECT id,v,created,fit FROM versions ORDER BY created DESC LIMIT ?", (MAX_ROWS["versions"],))][::-1]
            out["forecasts"] = [dict(id=i, i_=n, v=v, issued=s, choice=c, p=json.loads(p)) for i, n, v, s, c, p in db.execute(
                "SELECT id,i,v,issued,choice,probabilities FROM forecasts ORDER BY i DESC LIMIT ?", (MAX_ROWS["forecasts"],))][::-1]
            out["scores"] = [dict(id=i, i_=n, y=y) for i, n, y in db.execute("SELECT id,i,y FROM scores ORDER BY i DESC LIMIT ?", (MAX_ROWS["outcomes"],))][::-1]
            out["totals"] = dict(history=db.execute("SELECT count(*) FROM history").fetchone()[0], last_history=db.execute("SELECT max(at) FROM history").fetchone()[0])
            db.execute("ROLLBACK")
    except (sqlite3.Error, ValueError):
        out["db_error"] = True
    return out
