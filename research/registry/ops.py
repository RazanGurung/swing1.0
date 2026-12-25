"""Operations document: worker health, data coverage, collectors, Track A verification status, host resources.

Strictly read-only and bounded:
  * crontab and launch scripts are only read; journalctl is only read; no unit is started, stopped or reloaded;
  * SQLite databases are opened mode=ro with query_only, and only small aggregate tables are touched (never a scan of
    a multi-million-row table);
  * the Track A report is read through an allowlist (window, status counters); nothing under verification/ is written;
  * a missing source yields state "unavailable" and never a zero.
Health is derived from observed activity (journal and state freshness), never from the mere existence of a config file."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sources import age_seconds, iso, read_json

HOME_DEFAULT = Path.home()


# ------------------------------------------------------------------ cron arithmetic

def _field(expr, lo, hi):
    out = set()
    for part in expr.split(","):
        step = 1
        if "/" in part:
            part, s = part.split("/", 1)
            step = int(s)
        if part in ("*", ""):
            a, b = lo, hi
        elif "-" in part:
            a, b = (int(x) for x in part.split("-", 1))
        else:
            a = b = int(part)
        out.update(range(a, b + 1, step))
    return {v for v in out if lo <= v <= hi}


def parse_cron_line(line):
    """'m h dom mon dow command' -> dict(fields..., command) or None (comments, env lines, malformed)."""
    line = line.strip()
    if not line or line.startswith("#") or "=" in line.split()[0]:
        return None
    f = line.split(None, 5)
    if len(f) < 6:
        return None
    try:
        c = dict(minute=_field(f[0], 0, 59), hour=_field(f[1], 0, 23), dom=_field(f[2], 1, 31), month=_field(f[3], 1, 12),
                 dow={v % 7 for v in _field(f[4], 0, 7)}, command=f[5], spec=" ".join(f[:5]), dom_any=f[2] == "*", dow_any=f[4] == "*")
    except ValueError:
        return None
    # An empty field means an out-of-range value: reject rather than schedule something that never fires.
    return c if all(c[k] for k in ("minute", "hour", "dom", "month", "dow")) else None


def cron_matches(c, t):
    dow = (t.weekday() + 1) % 7
    day_ok = (t.day in c["dom"]) if c["dow_any"] else (dow in c["dow"]) if c["dom_any"] else (t.day in c["dom"] or dow in c["dow"])
    return t.minute in c["minute"] and t.hour in c["hour"] and t.month in c["month"] and day_ok


def next_fires(c, now, count=3, horizon_minutes=8 * 24 * 60):
    t = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    out = []
    for _ in range(horizon_minutes):
        if cron_matches(c, t):
            out.append(t)
            if len(out) == count:
                break
        t += timedelta(minutes=1)
    return out


def interval_seconds(c, now):
    f = next_fires(c, now, 4)
    gaps = [(b - a).total_seconds() for a, b in zip(f, f[1:])]
    return min(gaps) if gaps else None


# ------------------------------------------------------------------ workers

UNIT_RE = re.compile(r"--unit=([A-Za-z0-9_.@-]+)")


def _env():
    """systemctl/journalctl --user need the user bus location, which non-login shells do not always export."""
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}" if hasattr(os, "getuid") else "")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={env['XDG_RUNTIME_DIR']}/bus")
    return env


def read_crontab():
    """Live crontab, or None. Inside the exporter's sandbox (NoNewPrivileges) the setgid crontab binary cannot run."""
    try:
        r = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=5, env=_env())
        return r.stdout if r.returncode == 0 and r.stdout.strip() else None
    except (OSError, subprocess.SubprocessError):
        return None


def crontab_snapshot(home):
    """Newest installed-crontab copy kept by the labs (state/combined.cron). Used only when `crontab -l` is unavailable."""
    best = None
    for pattern in ("*/state/combined.cron", "*/*/state/combined.cron", "*/combined.cron", "*/*/combined.cron"):
        for p in Path(home).glob(pattern):
            try:
                m = p.stat().st_mtime
                if best is None or m > best[0]:
                    best = (m, p)
            except OSError:
                continue
    if not best:
        return None, None
    try:
        return best[1].read_text(), f"snapshot {best[1].relative_to(home)} ({iso(int(best[0] * 1000))})"
    except OSError:
        return None, None


def read_schedule(home):
    live = read_crontab()
    if live is not None:
        return live, "crontab -l"
    text, src = crontab_snapshot(home)
    return text, src


def journal_unit(unit, limit=80):
    try:
        r = subprocess.run(["journalctl", "--user", "-u", f"{unit}.service", "-o", "json", "--no-pager", "-n", str(limit)],
                           capture_output=True, text=True, timeout=8, env=_env())
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    started, ok, failed = [], [], []
    for line in r.stdout.splitlines():
        try:
            e = json.loads(line)
            ts = int(e["__REALTIME_TIMESTAMP"]) // 1000
            msg = e.get("MESSAGE", "")
            if not isinstance(msg, str):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        if msg.startswith("Started "):
            started.append(ts)
        elif "Failed with result" in msg or re.search(r"Main process exited, code=\w+, status=(?!0/)", msg):
            failed.append((ts, msg[:160]))
        elif "Deactivated successfully" in msg or msg.startswith("Finished "):
            ok.append(ts)
    return dict(started=started, ok=ok, failed=failed)


def unit_active(unit):
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", f"{unit}.service"], capture_output=True, text=True, timeout=4, env=_env())
        return r.stdout.strip() == "active"
    except (OSError, subprocess.SubprocessError):
        return None


def state_freshness(lab_dir):
    """Newest modification time among the lab's state files (derived heartbeat; labelled as such)."""
    lab = Path(lab_dir)
    state = lab / "state"
    newest = None
    try:
        # Labs keep a state/ directory; small supervisors only touch a *.lock file on every run.
        pool = state.iterdir() if state.is_dir() else (p for p in lab.iterdir() if p.name.endswith(".lock"))
        for p in pool:
            if p.is_file() and not p.name.endswith((".cron", ".orig", ".gz")):
                m = p.stat().st_mtime
                newest = m if newest is None or m > newest else newest
    except OSError:
        return None
    return int(newest * 1000) if newest else None


def judge(now_ms, interval, last_started, last_ok, last_failed, running, state_ms, persistent=False):
    """Health from observed activity only. Returns (state, explanation)."""
    if interval is None:
        return "unknown", "The cron schedule could not be interpreted."
    horizon = max(interval * 2.5, 600)
    # "failed" means the latest run failed. A failure followed by a later start is history, surfaced as last_error.
    if last_failed and (last_ok is None or last_failed[0] > last_ok) and (last_started is None or last_failed[0] >= last_started - 2000):
        return "failed", f"The most recent run failed: {last_failed[1]}"
    if running and persistent:
        return "running", "A long-running service is active; cron only restarts it if it exits."
    ref = last_started if last_started is not None else state_ms
    basis = "journal" if last_started is not None else "state-file modification (derived)"
    if ref is None:
        return "unknown", "No journal entry or state file shows this worker has ever run."
    age = (now_ms - ref) / 1000
    if age <= horizon:
        return ("running" if running else "healthy"), f"Last activity {int(age // 60)} min ago ({basis}); cadence {int(interval // 60)} min."
    if age <= horizon * 4:
        return "delayed", f"Last activity {int(age // 60)} min ago ({basis}); expected about every {int(interval // 60)} min."
    return "stale", f"No activity for {int(age // 60)} min ({basis}); expected about every {int(interval // 60)} min."


def workers(now, home=HOME_DEFAULT, cron_text=None, journal=journal_unit, active=unit_active):
    source = "crontab -l"
    if cron_text is None:
        text, source = read_schedule(home)
    else:
        text = cron_text
    if text is None:
        return dict(state="unavailable", items=[], note="Neither the crontab nor an installed-crontab snapshot could be read.")
    now_ms = int(now.timestamp() * 1000)
    items = []
    for line in text.splitlines():
        c = parse_cron_line(line)
        if not c:
            continue
        tokens = [t for t in c["command"].split() if t.endswith(".sh")]
        script = Path(tokens[-1]) if tokens else None
        lab = script.parent if script else None
        try:
            name = str(lab.relative_to(home)) if lab else c["command"][:40]
        except ValueError:
            name = lab.name if lab else c["command"][:40]
        unit = None
        if script and script.exists():
            try:
                um = UNIT_RE.search(script.read_text(errors="ignore"))
                unit = um.group(1) if um else None
            except OSError:
                pass
        interval = interval_seconds(c, now)
        j = journal(unit) if unit else None
        started = max(j["started"]) if j and j["started"] else None
        ok = max(j["ok"]) if j and j["ok"] else None
        failed = max(j["failed"]) if j and j["failed"] else None
        st_ms = state_freshness(lab) if lab else None
        run = active(unit) if unit else None
        # A unit that is active although its last start is old is a persistent service (cron only supervises it).
        persistent = bool(run) and started is not None and (now_ms - started) / 1000 > (interval or 0) * 2.5
        state, why = judge(now_ms, interval, started, ok, failed, bool(run), st_ms, persistent)
        nxt = next_fires(c, now, 1)
        items.append(dict(
            name=name, schedule=c["spec"], interval_seconds=interval, unit=unit, state=state, explanation=why, running=bool(run),
            last_started_at=iso(started) if started else None, last_success_at=iso(ok) if ok else None,
            last_error=dict(at=iso(failed[0]), message=failed[1]) if failed else None,
            failed_runs_in_journal=len(j["failed"]) if j else None,
            journal_state="ok" if j is not None else "unavailable", state_updated_at=iso(st_ms) if st_ms else None,
            next_execution=nxt[0].strftime("%Y-%m-%dT%H:%M:%SZ") if nxt else None,
            runtime_note="Runtime, CPU and memory per run are not recorded by the workers."))
    return dict(state="ok" if items else "empty", items=items, schedule_source=source, source=f"{source}, systemd user journal, state file mtimes",
                note="Health is derived from observed activity. A configuration file alone never counts as healthy.")


# ------------------------------------------------------------------ data coverage

def _ro(path):
    db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=0.5)
    db.execute("PRAGMA query_only=ON")
    return db


def archive_coverage(root, now):
    root = Path(root)
    p = root / "state" / "events.db"
    if not p.exists():
        return dict(state="unavailable", message="Market archive database not found.")
    now_ms = int(now.timestamp() * 1000)
    out = dict(state="ok", streams=[], feeds=[], hourly=[])
    try:
        with closing(_ro(p)) as db:
            db.execute("BEGIN")
            for stream, minutes, recv, ins, first, last, src in db.execute(
                    "SELECT stream,count(*),sum(received),sum(inserted),min(first_ms),max(last_ms),max(max_source) FROM coverage GROUP BY stream"):
                out["streams"].append(dict(stream=stream, active_minutes=minutes, received=recv, unique_saved=ins, duplicates=(recv or 0) - (ins or 0),
                                           earliest=iso(first) if first else None, latest_observation=iso(last) if last else None,
                                           latest_source=iso(src) if src else None, age_seconds=(now_ms - last) / 1000 if last else None,
                                           expected_interval=("event-driven (no fixed interval)" if stream.startswith("liquidations_") else "continuous stream (per-minute buckets)"),
                                           event_driven=stream.startswith("liquidations_")))
            since = (now_ms // 3600000 - 72) * 60
            for hr, stream, recv in db.execute(
                    "SELECT minute/60 AS h,stream,sum(received) FROM coverage WHERE minute>=? GROUP BY h,stream ORDER BY h", (since,)):
                out["hourly"].append(dict(hour=iso(hr * 3600000), stream=stream, received=recv))
            for feed, attempt, success, err in db.execute("SELECT feed,attempt,success,error FROM polls"):
                out["feeds"].append(dict(feed=feed, last_attempt=iso(attempt) if attempt else None, last_success=iso(success) if success else None, error=err,
                                         age_seconds=(now_ms - success) / 1000 if success else None))
            db.execute("ROLLBACK")
    except sqlite3.Error as exc:
        return dict(state="unavailable", message=f"Archive database not readable ({type(exc).__name__}).")
    health = read_json(root / "state" / "health.json") or {}
    out["heartbeat"] = dict(at=iso(health["at"]) if health.get("at") else None, age_seconds=(now_ms - health["at"]) / 1000 if health.get("at") else None,
                            links={k: dict(connected=v.get("connected"), last_frame=iso(v["lastFrame"]) if v.get("lastFrame") else None) for k, v in (health.get("links") or {}).items()},
                            problems=health.get("problems"))
    return out


def candle_coverage(db_path, now):
    p = Path(db_path)
    if not p.exists():
        return dict(state="unavailable")
    now_ms = int(now.timestamp() * 1000)
    out = dict(state="ok", candles=[], perps=[])
    try:
        with closing(_ro(p)) as db:
            db.execute("BEGIN")
            for sym, tf, n, lo, hi, obs in db.execute("SELECT symbol,timeframe,count(*),min(open_time_ms),max(open_time_ms),max(observed_at_ms) FROM candle_observations GROUP BY symbol,timeframe"):
                out["candles"].append(dict(symbol=sym, timeframe=tf, records=n, earliest_open=iso(lo), latest_open=iso(hi), latest_observation=iso(obs), age_seconds=(now_ms - obs) / 1000,
                                           expected_interval="4h bars observed by the JEV snapshot collector"))
            for sym, n, lo, hi, obs in db.execute("SELECT symbol,count(*),min(source_ms),max(source_ms),max(observed_ms) FROM perp_snapshots_v1 GROUP BY symbol"):
                out["perps"].append(dict(symbol=sym, records=n, earliest_source=iso(lo), latest_source=iso(hi), latest_observation=iso(obs), age_seconds=(now_ms - obs) / 1000,
                                         fields="open interest, funding rate, mark price"))
            db.execute("ROLLBACK")
    except sqlite3.Error as exc:
        return dict(state="unavailable", message=f"Market database not readable ({type(exc).__name__}).")
    return out


def history_coverage(root, now):
    st = read_json(Path(root) / "state" / "status.json")
    if not isinstance(st, dict):
        return dict(state="unavailable", message="History status not readable.")
    series = []
    for k, s in (st.get("series") or {}).items():
        series.append(dict(series=k, total=s.get("total"), hot=s.get("hot"), cold=s.get("cold"), start=s.get("start"), through=s.get("through"), missing=s.get("missing"),
                           within_grace=s.get("within_grace"), beyond_window=s.get("beyond_window"), open_ranges=s.get("open_ranges"), status=s.get("status"),
                           first_gaps=[[iso(a), iso(b)] for a, b in (s.get("first_gaps") or [])[:5]]))
    return dict(state="ok", at=st.get("at"), age_seconds=age_seconds(st.get("at"), now), snapshot=st.get("snapshot"), stale=st.get("stale"), rejected_snapshots=st.get("rejected_snapshots"),
                series=series, note="Historical backfill from the candle snapshot; 'missing' counts bars not yet recovered.")


# ------------------------------------------------------------------ Track A verification (read-only allowlist)

def verification(root, now):
    r = read_json(Path(root) / "report.json")
    w = read_json(Path(root) / "window.json")
    if not isinstance(r, dict):
        return dict(state="unavailable", message="The verification report is not readable.")
    latest = r.get("latest") or {}
    start, end = r.get("start"), r.get("end")
    elapsed = None
    try:
        a, b = datetime.fromisoformat(start), datetime.fromisoformat(end)
        elapsed = max(0.0, min(1.0, (now - a).total_seconds() / (b - a).total_seconds()))
    except (TypeError, ValueError):
        pass
    return dict(state="ok", status=r.get("status"), compromised=r.get("compromised"), start=start, end=end, as_of=r.get("as_of"), age_seconds=age_seconds(r.get("as_of"), now),
                elapsed_fraction=elapsed, seconds_remaining=None if not end else max(0, int((datetime.fromisoformat(end) - now).total_seconds())),
                checks=r.get("checks"), longest_check_gap_seconds=r.get("longest_check_gap_seconds"), recorded_interventions=r.get("recorded_interventions"),
                integrity_errors=r.get("trial_integrity_errors"), latest=dict(state=latest.get("state"), checked_at=latest.get("checked_at"), gap_seconds=latest.get("gap_seconds"),
                                                                                changed_files=latest.get("changed_files")),
                model=(w or {}).get("model"), protected_files=len((w or {}).get("files") or {}),
                note="Read-only view of the verifier's own report. This dashboard never writes to, or alters, the verification directory.")


# ------------------------------------------------------------------ host resources

def resources(now, home=HOME_DEFAULT, state_dirs=()):
    out = dict(state="ok")
    try:
        mem = {k: int(v.split()[0]) * 1024 for k, v in (ln.split(":", 1) for ln in Path("/proc/meminfo").read_text().splitlines())}
        out["memory"] = dict(total_bytes=mem["MemTotal"], available_bytes=mem["MemAvailable"], used_bytes=mem["MemTotal"] - mem["MemAvailable"],
                             swap_total_bytes=mem.get("SwapTotal"), swap_used_bytes=(mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)))
        out["load"] = dict(zip(("1m", "5m", "15m"), (float(x) for x in Path("/proc/loadavg").read_text().split()[:3])), cpus=os.cpu_count())
    except (OSError, KeyError, ValueError):
        out["state"] = "partial"
    try:
        u = shutil.disk_usage(home)
        out["disk"] = dict(total_bytes=u.total, used_bytes=u.used, free_bytes=u.free)
    except OSError:
        out["state"] = "partial"
    stores = []
    for label, d in state_dirs:
        try:
            size = sum(p.stat().st_size for p in Path(d).iterdir() if p.is_file())
            stores.append(dict(label=label, bytes=size))
        except OSError:
            stores.append(dict(label=label, bytes=None))
    out["storage"] = stores
    out["gpu"] = dict(state="not_collected", note="GPU metrics are published separately by the research service, when available.")
    return out


def collect(now, home=HOME_DEFAULT):
    home = Path(home)
    lab = home / "jev-lab"
    state_dirs = [(n, home / n / "state") for n in ("market-archive", "paper-lab", "central-lab", "paper-feed", "knowledge-lab", "hypothesis-lab",
                                                      "evaluation-lab", "ml-evaluation", "analytical-evaluation", "trackb-ml", "trackb-structure")]
    state_dirs.append(("jev-lab/history", lab / "history" / "state"))
    return dict(
        workers=workers(now, home), market_archive=archive_coverage(home / "market-archive", now),
        candles=candle_coverage(lab / "research" / "storage" / "jev_market.db", now), history=history_coverage(lab / "history", now),
        track_a=verification(lab / "verification", now), resources=resources(now, home, state_dirs),
        sources=["crontab -l", "systemd user journal", "market-archive/state/events.db (coverage, polls)", "jev_market.db (candle_observations, perp_snapshots_v1)",
                 "jev-lab/history/state/status.json", "jev-lab/verification/report.json (read-only)", "/proc, disk usage"])
