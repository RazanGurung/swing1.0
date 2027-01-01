"""Coverage counts distinct time slots. Missing slots remain missing."""
STEP = 300_000
BAR = 14_400_000


def perps(db, at):
    start = db.execute("SELECT value FROM collector_metadata WHERE key='perps_first_slot_ms'").fetchone()[0]
    # A scheduled run has 45s plus timer jitter. Allow a minute before counting it.
    end = (at-60_000)//STEP
    first = max(start//STEP, end-287)
    expected = max(0, end-first+1)
    complete, = db.execute("""
        SELECT count(*) FROM (
          SELECT observed_ms/? AS slot FROM perp_snapshots_v1
          WHERE observed_ms BETWEEN ? AND ? AND symbol IN ('BTC','ETH')
          GROUP BY slot HAVING count(distinct symbol)=2
        )""", (STEP, first*STEP, min(at,(end+1)*STEP-1))).fetchone()
    failures, duplicates = db.execute("""
        SELECT count(distinct CASE WHEN status NOT IN ('inserted','duplicate')
                      THEN observed_ms END), count(CASE WHEN status='duplicate' THEN 1 END)
        FROM perp_polls_v1 WHERE observed_ms BETWEEN ? AND ?""",
        (at-86400000, at)).fetchone()
    stamp, = db.execute('SELECT min(source_ms) FROM (SELECT source_ms FROM perp_polls_v1 ORDER BY id DESC LIMIT 2)').fetchone()
    return dict(coverage=f"{complete}/{expected} paired 5m slots (24h)",
                missing_intervals=expected-complete, failed_polls_24h=failures,
                duplicate_assets_24h=duplicates, oldest_latest_source_ms=stamp,
                first_scheduled_ms=start, latest_due_missing=bool(expected and
                db.execute("""SELECT count(distinct symbol) FROM perp_snapshots_v1
                    WHERE observed_ms BETWEEN ? AND ?""",
                    (end*STEP, min(at,(end+1)*STEP-1))).fetchone()[0] < 2))


def candles(db, at):
    start = db.execute("SELECT value FROM collector_metadata WHERE key='collector_started_at_ms'").fetchone()[0]
    first = (start+BAR-1)//BAR
    end = (at-1800000)//BAR
    total = max(0, end-first+1)*2
    timely, present = db.execute("""
        SELECT count(CASE WHEN delay BETWEEN 0 AND 1800000 THEN 1 END),
               count(CASE WHEN closed BETWEEN ? AND ? THEN 1 END)
        FROM (SELECT close_time_ms+1 AS closed, min(observed_at_ms)-close_time_ms-1 AS delay
              FROM candle_observations WHERE prospective=1 AND timeframe='4h'
              GROUP BY symbol,open_time_ms)""",(first*BAR,end*BAR)).fetchone()
    return dict(timely_candles=timely, missing_intervals=total-present)
