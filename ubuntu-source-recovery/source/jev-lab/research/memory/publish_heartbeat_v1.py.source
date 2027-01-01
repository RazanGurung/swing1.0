import sqlite3
import shutil
import time

from datetime import datetime, timezone
from pathlib import Path
from contextlib import closing

from ingestion.coverage_v1 import candles, perps
from memory.publish_dashboard import collect
from memory.jev_publish import write_snapshot

ROOT = Path(__file__).resolve().parents[1]
PUBLISH = ROOT / "runtime/publish"
MARKET_DB = ROOT / "storage/jev_market.db"


def utc(ms):
    return datetime.fromtimestamp(
        ms / 1000, timezone.utc
    ).isoformat()


def market_health():

    now = time.time_ns() // 1000000

    with closing(sqlite3.connect(
        MARKET_DB.as_uri() + "?mode=ro",
        uri=True,
        timeout=15
    )) as conn:

        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")

        stats = candles(conn, now)
        latest = conn.execute("""
            SELECT *
            FROM collection_runs
            ORDER BY id DESC
            LIMIT 1
        """).fetchone()

        last_good = conn.execute("""
            SELECT MAX(collected_at_ms)
            FROM collection_runs
            WHERE snapshot_stale = 0
        """).fetchone()[0]

        prospective = conn.execute("""
            SELECT COUNT(*)
            FROM (
                SELECT DISTINCT
                    symbol, timeframe, open_time_ms
                FROM candle_observations
                WHERE prospective = 1
            )
        """).fetchone()[0]

        total = conn.execute("""
            SELECT COUNT(*)
            FROM candle_observations
        """).fetchone()[0]

        runs = conn.execute("""
            SELECT COUNT(*) FROM collection_runs
        """).fetchone()[0]

    status = "unavailable"

    if latest:

        fresh = (
            not latest["snapshot_stale"]
            and 0 <= now-latest["collected_at_ms"] <= 1800000
            and 0 <= now-latest["snapshot_saved_at_ms"] <= 1800000
        )

        status = "online" if fresh else "stale"

    source = {
        "id": "jev-btc-eth-candles",
        "name": "JEV BTC and ETH 4H candle collector",
        "kind": "market",
        "status": status,
        "collection_runs": runs,
        "stored_versions": total,
        "prospective_candles": prospective
    }

    if last_good is not None:
        source["last_success_at"] = utc(last_good)

    if latest:
        source["snapshot_saved_at"] = utc(
            latest["snapshot_saved_at_ms"]
        )

    source.update(stats)
    source["coverage"] = f"{stats['timely_candles']}/{prospective} timely prospective"
    return source


def host_resources():

    mem = {}

    for line in Path("/proc/meminfo").read_text().splitlines():

        key, value = line.split(":", 1)
        parts = value.split()

        if parts:
            mem[key] = int(parts[0]) * 1024

    def cpu_sample():

        fields = Path("/proc/stat").read_text().splitlines()[0]
        values = list(map(int, fields.split()[1:9]))

        return sum(values), values[3] + values[4]

    total_a, idle_a = cpu_sample()

    time.sleep(0.25)

    total_b, idle_b = cpu_sample()

    elapsed = total_b-total_a
    idle = idle_b-idle_a

    disk = shutil.disk_usage(ROOT)

    result = {
        "memory": {
            "total_bytes": mem["MemTotal"],
            "used_bytes": mem["MemTotal"]-mem["MemAvailable"]
        },
        "storage": {
            "total_bytes": disk.total,
            "used_bytes": disk.used
        }
    }

    if elapsed > 0:
        result["cpu_percent"] = round(
            100 * (elapsed-idle) / elapsed, 2
        )

    return result



def orchestration_health():

    queue_db = ROOT / "storage/jev_orchestrator.db"

    with closing(sqlite3.connect(
        queue_db.as_uri() + "?mode=ro",
        uri=True,
        timeout=15
    )) as conn:

        conn.execute("BEGIN")

        tables = {
            row[0]
            for row in conn.execute("""
                SELECT name FROM sqlite_master
                WHERE type = 'table'
            """)
        }

        def counts(table):

            if table not in tables:
                return {}

            return dict(conn.execute(
                f"SELECT status, COUNT(*) "
                f"FROM {table} GROUP BY status"
            ).fetchall())

        jobs = counts("jobs")
        events = counts("market_events")
        plans = counts("experiment_plans")
        attempts = counts("investigation_attempts")
        analyses = counts("analysis_attempts")

        recovered = 0
        if "investigation_attempts" in tables:
            recovered = conn.execute("""SELECT count(*) FROM investigation_attempts
                WHERE status='registered' AND attempt>1""").fetchone()[0]
        outcomes = None

        if "event_outcomes" in tables:

            outcomes = conn.execute("""
                SELECT COUNT(*)
                FROM event_outcomes
                WHERE prospective_eligible = 1
            """).fetchone()[0]

    return {
        "jobs": jobs,
        "events": events,
        "attempts": attempts,
        "recovered": recovered,
        "analyses": analyses,
        "plans": plans,
        "eligible_outcomes": outcomes,
        "pending": (
            jobs.get("pending", 0)
            + events.get("research_pending", 0)
        ),
        "running": (
            jobs.get("running", 0)
            + events.get("investigating", 0)
        )
    }


def display_source(item):
    # Research Lab renders only the first eight columns.
    keys = ("name","status","coverage","missing_intervals","stored_versions",
            "last_success_at","failed_polls_24h","id")
    return {key: item.get(key) for key in keys} | item


def research_quality():
    from orchestration.performance_v1 import latest
    path=ROOT/"storage/jev_orchestrator.db"
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        result=latest(db)
    if not result:
        return "Research evaluation pending. "
    report=result["report"]
    plans=report["proposals"]
    audited=report["reproduction"]
    write_snapshot(PUBLISH, "performance.json", {"research_quality": result})
    if result["state"]!="current":
        return f"Research evaluation {result['state']}. "
    judged=plans['supported']['denominator']
    checked=audited['reproduced']
    evidence=(f"{checked['numerator']}/{checked['denominator']} reproduced"
              if checked['denominator'] else "no completed audits")
    summary=(f"Research quality — {plans['total']} proposals, {judged} scientifically decided, "
             f"shared tests {plans['shared_measurements']}, {evidence}. "
             f"Recurring issues {len(report['recurring_across_tasks'])}. ")
    if audited['integrity_alerts'] or audited['audit_errors']:
        summary+=f"Evidence alerts {audited['integrity_alerts']}, audit errors {audited['audit_errors']}. "
    return summary


def main():

    evaluations, registries = collect()

    write_snapshot(
        PUBLISH,
        "model_evaluations.json",
        evaluations
    )

    for name, records in registries.items():
        write_snapshot(PUBLISH, f"{name}.json", records)

    market = market_health()
    sources = [market]
    try:
        from ingestion.collect_perps_v1 import health, now
        at = now()
        derivative = health(MARKET_DB, at)
        with closing(sqlite3.connect(MARKET_DB.as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
            db.execute("BEGIN")
            derivative.update(perps(db, at))
        if derivative["latest_due_missing"] and derivative["status"] == "online":
            derivative["status"] = "stale"
        sources.append(derivative)
    except (ImportError, sqlite3.Error, ValueError, OverflowError, OSError) as exc:
        print("Perpetual snapshot health unavailable", type(exc).__name__)
        sources.append(dict(id="jev-perps-v1", name="JEV BTC/ETH perpetual snapshots",
                            kind="market", status="unavailable"))

    write_snapshot(
        PUBLISH,
        "data_sources.json",
        {"sources": [display_source(item) for item in sources]}
    )

    write_snapshot(
        PUBLISH,
        "resources.json",
        host_resources()
    )

    status = {
        "producer": "jev-research-publisher",
        "research_version": "0.4",
        "stage": "evidence_monitoring",
        "stage_detail": (
            f"Market collector: {market['status']}. "
            f"Prospective candles: {market['prospective_candles']}. "
            "Autonomous experiment execution not yet configured."
        )
    }

    successes = [x["last_success_at"] for x in sources if x.get("last_success_at")]
    if successes:
        status["last_data_collection_at"] = max(successes, key=datetime.fromisoformat)

    progress = orchestration_health()

    status["queue"] = {
        "pending": progress["pending"],
        "running": progress["running"]
    }

    if progress["running"]:
        status["stage"] = "research_analysis"

    try:
        summary=research_quality()
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, ImportError) as exc:
        print("Research evaluation unavailable",type(exc).__name__)
        summary="Research evaluation unavailable. "
    status["stage_detail"] = (
        f"{summary}"
        f"Candles: {market['status']}, {market['coverage']}. "
        f"Perps: {sources[1]['status']}, {sources[1].get('coverage','coverage unknown')}. "
        f"Prospective candles: {market['prospective_candles']}. "
        f"Failed investigations: {progress['events'].get('failed', 0)}. "
        f"Recovered investigations: {progress['recovered']}. "
        f"Investigation attempts rejected: {progress['attempts'].get('rejected', 0)+progress['attempts'].get('exhausted', 0)}. "
        f"Investigations needing review: {progress['events'].get('needs_review', 0)}. "
        f"Abstentions: {progress['events'].get('abstained', 0)}. "
        f"Analysis retries scheduled to date: {progress['analyses'].get('retry', 0)}. "
        f"Events with proposals: {progress['events'].get('hypotheses_proposed', 0)}. "
        f"Failed analyses: {progress['jobs'].get('failed', 0)}. "
        f"Analysis drafts awaiting review: "
        f"{progress['jobs'].get('awaiting_review', 0)}. "
        f"Plans needing review: {progress['plans'].get('needs_review', 0)}. "
        f"Plans waiting for data: "
        f"{progress['plans'].get('waiting_data', 0)}. "
        f"Plans waiting for capabilities: "
        f"{progress['plans'].get('waiting_capability', 0)}. "
        f"Plans waiting for methods: "
        f"{progress['plans'].get('waiting_method', 0)}. "
        f"Eligible measured outcomes: "
        f"{progress['eligible_outcomes']}. "
        "Scientific promotion and real execution disabled."
    )

    write_snapshot(
        PUBLISH,
        "status.json",
        status
    )

    print("Research heartbeat published")
    print("Market collector:", market["status"])
    print("Collection runs:", market["collection_runs"])
    print("Prospective candles:", market["prospective_candles"])


if __name__ == "__main__":
    main()
