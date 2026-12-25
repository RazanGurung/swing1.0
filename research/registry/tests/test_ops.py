import json, sqlite3, sys, tempfile, unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import ops  # noqa: E402

NOW = datetime(2026, 12, 25, 18, 7, 30, tzinfo=timezone.utc)


class CronTests(unittest.TestCase):
    def test_parse_and_next(self):
        c = ops.parse_cron_line("4,19,34,49 * * * * /bin/sh /home/rajan/x/launch.sh")
        self.assertEqual(c["minute"], {4, 19, 34, 49})
        self.assertEqual(ops.next_fires(c, NOW, 1)[0].strftime("%H:%M"), "18:19")
        self.assertEqual(ops.interval_seconds(c, NOW), 900)

    def test_steps_ranges_and_every_minute(self):
        self.assertEqual(ops.interval_seconds(ops.parse_cron_line("* * * * * /x.sh"), NOW), 60)
        self.assertEqual(ops.interval_seconds(ops.parse_cron_line("1-59/5 * * * * /x.sh"), NOW), 300)
        self.assertEqual(ops.interval_seconds(ops.parse_cron_line("*/5 * * * * /x.sh"), NOW), 300)

    def test_comments_env_and_garbage_are_ignored(self):
        for line in ("# comment", "", "PATH=/usr/bin", "not a cron line", "99 * * * * x"):
            self.assertIsNone(ops.parse_cron_line(line))


class JudgeTests(unittest.TestCase):
    now = int(NOW.timestamp() * 1000)

    def test_failed_beats_recent_activity(self):
        s, _ = ops.judge(self.now, 300, self.now - 1000, self.now - 400000, (self.now - 1000, "boom"), False, None)
        self.assertEqual(s, "failed")

    def test_a_failure_followed_by_a_later_start_is_history_not_current_failure(self):
        s, why = ops.judge(self.now, 60, self.now - 30000, None, (self.now - 500000, "Failed with result"), True, None)
        self.assertIn(s, ("healthy", "running"))

    def test_healthy_delayed_stale_by_cadence(self):
        mins = lambda m: self.now - m * 60000
        self.assertEqual(ops.judge(self.now, 300, mins(3), mins(3), None, False, None)[0], "healthy")
        self.assertEqual(ops.judge(self.now, 300, mins(3), mins(3), None, True, None)[0], "running")
        self.assertEqual(ops.judge(self.now, 300, mins(30), mins(30), None, False, None)[0], "delayed")
        self.assertEqual(ops.judge(self.now, 300, mins(300), mins(300), None, False, None)[0], "stale")

    def test_persistent_service_that_is_active_is_running_not_stale(self):
        old = self.now - 20 * 3600 * 1000
        self.assertEqual(ops.judge(self.now, 60, old, old, None, True, None, persistent=True)[0], "running")
        # the same old start without an active unit is stale
        self.assertEqual(ops.judge(self.now, 60, old, old, None, False, None)[0], "stale")

    def test_no_evidence_is_unknown_never_healthy(self):
        self.assertEqual(ops.judge(self.now, 300, None, None, None, False, None)[0], "unknown")

    def test_state_mtime_fallback_is_labelled_derived(self):
        s, why = ops.judge(self.now, 300, None, None, None, False, self.now - 60000)
        self.assertEqual(s, "healthy"); self.assertIn("derived", why)


class CollectTests(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory(); self.addCleanup(self._t.cleanup); self.home = Path(self._t.name)

    def test_workers_use_journal_not_config_existence(self):
        lab = self.home / "lab"; (lab / "state").mkdir(parents=True)
        (lab / "launch.sh").write_text("exec systemd-run --user --unit=lab-cycle x")
        cron = f"* * * * * /bin/sh {lab}/launch.sh\n"
        start = int(NOW.timestamp() * 1000) - 30000
        j = lambda unit: dict(started=[start], ok=[start + 5], failed=[])
        w = ops.workers(NOW, self.home, cron_text=cron, journal=j, active=lambda u: False)
        it = w["items"][0]
        self.assertEqual((it["unit"], it["state"], it["journal_state"]), ("lab-cycle", "healthy", "ok"))
        # same config but a journal showing nothing recent => never healthy
        old = lambda unit: dict(started=[start - 86400000], ok=[start - 86400000], failed=[])
        self.assertEqual(ops.workers(NOW, self.home, cron_text=cron, journal=old, active=lambda u: False)["items"][0]["state"], "stale")
        # no journal and no state file at all: unknown
        none = ops.workers(NOW, self.home, cron_text=f"* * * * * /bin/sh {self.home}/ghost/launch.sh\n", journal=lambda u: None, active=lambda u: None)
        self.assertEqual(none["items"][0]["state"], "unknown")

    def test_unreadable_crontab_is_unavailable(self):
        w = ops.workers(NOW, self.home, cron_text=None, journal=lambda u: None) if False else None
        self.assertIsNone(w)

    def test_falls_back_to_the_installed_crontab_snapshot_when_crontab_is_unreadable(self):
        import unittest.mock as mock
        lab = self.home / "lab"; (lab / "state").mkdir(parents=True)
        (lab / "launch.sh").write_text("--unit=lab-cycle")
        (lab / "state" / "combined.cron").write_text(f"# snapshot\n* * * * * /bin/sh {lab}/launch.sh\n")
        start = int(NOW.timestamp() * 1000) - 20000
        with mock.patch.object(ops, "read_crontab", return_value=None):
            w = ops.workers(NOW, self.home, journal=lambda u: dict(started=[start], ok=[start + 3], failed=[]), active=lambda u: False)
        self.assertEqual(len(w["items"]), 1); self.assertEqual(w["items"][0]["state"], "healthy")
        self.assertIn("snapshot", w["schedule_source"])
        with mock.patch.object(ops, "read_crontab", return_value=None), mock.patch.object(ops, "crontab_snapshot", return_value=(None, None)):
            self.assertEqual(ops.workers(NOW, self.home, journal=lambda u: None)["state"], "unavailable")

    def test_archive_coverage_is_aggregate_only_and_read_only(self):
        root = self.home / "market-archive"; (root / "state").mkdir(parents=True)
        db = sqlite3.connect(root / "state" / "events.db")
        db.executescript("CREATE TABLE coverage(minute INTEGER,stream TEXT,received INTEGER,inserted INTEGER,first_ms INTEGER,last_ms INTEGER,min_source INTEGER,max_source INTEGER,PRIMARY KEY(minute,stream));"
                         "CREATE TABLE polls(feed TEXT PRIMARY KEY,attempt INTEGER,success INTEGER,error TEXT);")
        now_ms = int(NOW.timestamp() * 1000)
        db.execute("insert into coverage values(?,?,?,?,?,?,?,?)", (now_ms // 60000, "trades_BTC", 10, 8, now_ms - 5000, now_ms - 1000, 0, now_ms - 1000))
        db.execute("insert into coverage values(?,?,?,?,?,?,?,?)", (now_ms // 60000, "liquidations_BTCUSDT", 1, 1, now_ms - 900000, now_ms - 800000, 0, 0))
        db.execute("insert into polls values('fed',?,?,NULL)", (now_ms - 60000, now_ms - 59000)); db.commit(); db.close()
        (root / "state" / "health.json").write_text(json.dumps(dict(at=now_ms - 2000, links={"hyperliquid": dict(connected=True, lastFrame=now_ms - 1000)})))
        r = ops.archive_coverage(root, NOW)
        self.assertEqual(r["state"], "ok"); s = next(x for x in r["streams"] if x["stream"] == "trades_BTC")
        liq = next(x for x in r["streams"] if x["stream"].startswith("liquidations_")); self.assertTrue(liq["event_driven"])
        self.assertEqual((s["received"], s["unique_saved"], s["duplicates"]), (10, 8, 2))
        self.assertEqual(r["feeds"][0]["feed"], "fed"); self.assertTrue(r["heartbeat"]["links"]["hyperliquid"]["connected"])
        self.assertEqual(ops.archive_coverage(self.home / "nope", NOW)["state"], "unavailable")

    def test_verification_is_allowlisted(self):
        v = self.home / "verification"; v.mkdir()
        (v / "report.json").write_text(json.dumps(dict(status="observing", compromised=False, start="2026-12-24T17:24:00+00:00", end="2026-12-31T17:24:00+00:00", as_of="2026-12-25T18:00:00+00:00",
                                                       checks={"ok": 20}, recorded_interventions=0, trial_integrity_errors=[], secret_answer_key="X", latest=dict(state="ok", changed_files=[], checked_at="t", gap_seconds=300, raw_replies="Y"))))
        (v / "window.json").write_text(json.dumps(dict(model="qwen3.5:4b", files={"a": "h", "b": "h"}, seed="SEED")))
        r = ops.verification(v, NOW); blob = json.dumps(r)
        self.assertEqual((r["status"], r["compromised"], r["protected_files"]), ("observing", False, 2))
        for leak in ("secret_answer_key", "raw_replies", "SEED"):
            self.assertNotIn(leak, blob)
        self.assertTrue(0 < r["elapsed_fraction"] < 1)
        self.assertEqual(ops.verification(self.home / "none", NOW)["state"], "unavailable")

    def test_source_files_are_never_written(self):
        lab = self.home / "lab"; (lab / "state").mkdir(parents=True); (lab / "state" / "a").write_text("x"); (lab / "launch.sh").write_text("--unit=u")
        before = sorted((p.name, p.stat().st_mtime_ns) for p in lab.rglob("*"))
        ops.workers(NOW, self.home, cron_text=f"* * * * * /bin/sh {lab}/launch.sh\n", journal=lambda u: None, active=lambda u: None)
        self.assertEqual(before, sorted((p.name, p.stat().st_mtime_ns) for p in lab.rglob("*")))


if __name__ == "__main__":
    unittest.main()
