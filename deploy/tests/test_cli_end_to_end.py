"""End-to-end migration sequence through the REAL command-line entry points, against a production-shaped installation root.

Reproduces the production blocker of 2027-01-02 (`apply` raised KeyError: 'receipt_digest' when it recorded MIGRATION_START because `load_receipt` returned the receipt without its verified digest)
and then runs the full sequence: inventory, plan, preflight, backup, rehearse, apply, verify, recover, for all six production databases and all 20 increments, plus hard interruptions (the process is
killed without cleanup) before the first migration, between migrations and after the last one. POSIX only (flock, symlinks, fork). Temporary directories only; nothing here touches a production file.

Set JEV_E2E_REAL_DBS=<dir holding fusion.sqlite, decision-evaluation.sqlite, rehabilitation.sqlite, promotion-sandbox.sqlite, promotion.sqlite, leverage.sqlite and evaluator.sqlite> to use private
consistent copies of the real databases instead of synthetic baselines. JEV_E2E_TRANSCRIPT=<file> appends every CLI result to a transcript."""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from orchestrator_support import REPO, load_engine, load_orchestrator, migrations_upto

POSIX = os.name == "posix"
SANDBOX = "correction-shadow-f43e4ce"
ENGINE_DIRS = {"fusion": "fusion-lab", "decision-evaluation": "decision-evaluation", "rehabilitation": "rehabilitation-lab", "promotion": "promotion-lab", "leverage": "leverage-lab"}
# component -> (engine key in orchestrator_support, baseline version) : the six production databases
BASELINES = {"fusion": ("fusion", 3), "decision-evaluation": ("decision-evaluation", 2), "rehabilitation": ("rehabilitation", 1),
             "promotion-sandbox": ("promotion", 6), "promotion": ("promotion", 1), "leverage": ("leverage", 1)}
TARGETS = {"fusion": 8, "decision-evaluation": 4, "rehabilitation": 4, "promotion-sandbox": 8, "promotion": 8, "leverage": 2}
ORDER = ["decision-evaluation", "leverage", "rehabilitation", "promotion-sandbox", "promotion", "fusion"]   # MIGRATION_ORDER: the one authoritative dependency order
INCREMENTS = sum(TARGETS[c] - BASELINES[c][1] for c in ORDER)
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null")
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "tests", ".git", "node_modules")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def build_release(dest, mode):
    """A candidate release tree: a clean Git checkout at a known revision ('git'), or a packaged layout with manifest/build-manifest.json ('package')."""
    dest = Path(dest)
    shutil.copytree(REPO / "research" / "ubuntu", dest / "research" / "ubuntu", ignore=IGNORE)
    sub = "deploy" if mode == "git" else "deployment"
    (dest / sub).mkdir()
    shutil.copyfile(REPO / "deploy" / "migration_orchestrator.py", dest / sub / "migration_orchestrator.py")
    orch = dest / sub / "migration_orchestrator.py"
    if mode == "git":
        for c in (["git", "init", "-q"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "release"]):
            subprocess.run(c, cwd=dest, check=True, env=GIT_ENV, capture_output=True)
        rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=dest, check=True, capture_output=True, text=True, env=GIT_ENV).stdout.strip()
    else:
        rev = hashlib.sha1(b"package-release").hexdigest()
        arts = {str(p.relative_to(dest)): {"sha256": sha(p)} for p in sorted(dest.rglob("*")) if p.is_file()}
        (dest / "manifest").mkdir()
        (dest / "manifest" / "build-manifest.json").write_text(json.dumps(dict(revision=rev, artifacts=arts)))
        (dest / "manifest" / "IDENTITY").write_text(hashlib.sha256(json.dumps(arts, sort_keys=True).encode()).hexdigest() + "\n")
    return rev, str(orch)


def seed(path):
    """One synthetic row per table that accepts it AND leaves the database foreign-key clean (production databases are; the backup refuses anything else)."""
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=OFF")
    n = 0
    for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT IN ('schema_migrations') ORDER BY rowid").fetchall():
        vals = []
        for cid, name, typ, notnull, dflt, pk in db.execute('PRAGMA table_info("%s")' % t).fetchall():
            typ = (typ or "").upper()
            vals.append(7 if ("INT" in typ or pk) else 1.5 if ("REAL" in typ or "FLOA" in typ or "NUM" in typ) else "seed-" + name)
        db.execute("SAVEPOINT s")
        try:
            db.execute('INSERT INTO "%s" VALUES(%s)' % (t, ",".join("?" * len(vals))), vals)
            if db.execute("PRAGMA foreign_key_check").fetchall():
                db.execute("ROLLBACK TO s")
            else:
                n += 1
        except sqlite3.Error:
            db.execute("ROLLBACK TO s")
        db.execute("RELEASE s")
    db.commit()
    db.close()
    return n


def build_db(key, version, path):
    mod, opener, takes_now, _ = load_engine(key)
    with mock.patch.object(mod, "MIGRATIONS", migrations_upto(mod, version)):
        db = opener(path)
        mod.migrate(db, 1_800_000_000_000) if takes_now else mod.migrate(db)
        db.close()


def build_install(home, real=None):
    """The service account's home: <engine>/current -> releases/v1 (with launch.sh), locks/launch.lock, state/*.db at the production baselines; the six unmigrated registry databases at their targets."""
    home = Path(home)
    for comp, d in ENGINE_DIRS.items():
        rel = home / d / "releases" / "v1"
        rel.mkdir(parents=True)
        shutil.copyfile(REPO / "research" / "ubuntu" / d / "launch.sh", rel / "launch.sh")
        (home / d / "locks").mkdir()
        (home / d / "locks" / "launch.lock").write_text("")
        os.symlink("releases/v1", home / d / "current")
    sb = home / SANDBOX
    (sb / "sandbox" / "promotion-lab" / "state").mkdir(parents=True)
    (sb / "run").write_text("#!/bin/sh\nexec 8>own.lock\nflock -n 8 || exit 0\n")
    (sb / "own.lock").write_text("")
    paths = {"fusion": home / "fusion-lab/state/fusion.db", "decision-evaluation": home / "decision-evaluation/state/evaluation.db", "rehabilitation": home / "rehabilitation-lab/state/rehabilitation.db",
             "promotion-sandbox": sb / "sandbox/promotion-lab/state/promotion.db", "promotion": home / "promotion-lab/state/promotion.db", "leverage": home / "leverage-lab/state/leverage.db"}
    for comp, p in paths.items():
        p.parent.mkdir(parents=True, exist_ok=True)
        if real:
            shutil.copyfile(Path(real) / (comp + ".sqlite"), p)
        else:
            build_db(BASELINES[comp][0], BASELINES[comp][1], p)
            seed(p)
    ev = home / "fusion-lab/state/evaluator.db"
    if real and (Path(real) / "evaluator.sqlite").exists():
        shutil.copyfile(Path(real) / "evaluator.sqlite", ev)
    else:
        db = sqlite3.connect(ev)
        db.execute("CREATE TABLE ev_reports(at_ms INTEGER, subject TEXT, versus TEXT, window TEXT, body TEXT)")
        db.execute("CREATE TABLE ev_runs(run_id INTEGER PRIMARY KEY, at_ms INTEGER)")
        db.execute("INSERT INTO ev_reports VALUES(1,'fusion-primary','Central','ALL','{}')")
        db.execute("INSERT INTO ev_runs VALUES(1,1)")
        db.commit()
        db.close()
    for name, rel, mech in (("weighting", "weighting-lab/state/weighting.db", 2), ("risk", "risk-lab/state/risk.db", 1), ("execution", "execution-lab/state/execution.db", 1)):
        p = home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(p)
        db.execute("PRAGMA user_version=%d" % mech)
        db.execute("CREATE TABLE t(x)")
        db.commit()
        db.close()
    for rel in ("regime-lab/state/regime.db", "replay-lab/state/replay.db"):
        p = home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(p)
        db.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY, applied_ms INTEGER)")
        db.execute("INSERT INTO schema_migrations VALUES(1,1)")
        db.commit()
        db.close()
    p = home / "economics-lab/state/economics.db"
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(p)
    db.execute("CREATE TABLE eco_meta(key TEXT PRIMARY KEY, value TEXT)")
    db.execute("INSERT INTO eco_meta VALUES('schema_version','1')")
    db.commit()
    db.close()
    return paths


DRIVER = textwrap.dedent('''
    import importlib.util, os, sys
    spec = importlib.util.spec_from_file_location("mo", os.environ["JEV_ORCH"]); mo = importlib.util.module_from_spec(spec); spec.loader.exec_module(mo)
    point, n, real = os.environ.get("JEV_KILL_AT", ""), [0], mo.run_migration
    def rm(*a, **k):
        n[0] += 1
        if point == "before:%d" % n[0]:
            os._exit(137)                       # SIGKILL-like: no finally, no cleanup
        r = real(*a, **k)
        if point == "after:%d" % n[0]:
            os._exit(137)
        return r
    mo.run_migration = rm
    if point == "marker":
        real_unlink = os.unlink
        def ul(p, *a, **k):
            if str(p).endswith("in-progress.json"):
                os._exit(137)                   # the marker is about to be removed
            return real_unlink(p, *a, **k)
        os.unlink = ul
    sys.exit(mo.main(sys.argv[1:]))
''')


@unittest.skipUnless(POSIX, "needs flock, symlinks and POSIX paths")
class EndToEnd(unittest.TestCase):
    mode = "git"

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.w = Path(self.t.name)
        self.rev, self.orch = build_release(self.w / "release", self.mode)
        self.home = self.w / "home"
        real = os.environ.get("JEV_E2E_REAL_DBS")
        self.paths = build_install(self.home, real)
        self.state, self.backup, self.copies = self.w / "state", self.w / "backup", self.w / "copies"
        (self.w / "driver.py").write_text(DRIVER)
        self.o = load_orchestrator()

    # --- helpers ------------------------------------------------------------------------------------------------------------------------------------------------------------
    def cli(self, *args, kill=None, expect=None):
        env = dict(os.environ, JEV_ORCH=self.orch, PYTHONDONTWRITEBYTECODE="1")
        if kill:
            env["JEV_KILL_AT"] = kill
        cmd = [sys.executable, str(self.w / "driver.py")] + list(args) if kill is not None else [sys.executable, "-I", self.orch] + list(args)
        r = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=900)
        t = os.environ.get("JEV_E2E_TRANSCRIPT")
        if t:
            with open(t, "a") as f:
                f.write("$ %s %s%s\n  rc=%s\n  stdout: %s\n  stderr: %s\n\n" % (self.mode, " ".join(args), " [kill=%s]" % kill if kill else "", r.returncode, r.stdout.strip()[-700:].replace("\n", " "), r.stderr.strip()[-500:].replace("\n", " ")))
        if expect is not None:
            self.assertEqual(r.returncode, expect, "%s -> rc %s\nstdout: %s\nstderr: %s" % (args, r.returncode, r.stdout[-1500:], r.stderr[-1500:]))
        return r

    def common(self):
        return ["--root", str(self.home), "--state-dir", str(self.state)]

    def version(self, comp):
        return self.o.version(str(self.paths[comp]), self.o.REGISTRY[comp]["mech"])

    def versions(self):
        return {c: self.version(c) for c in ORDER}

    def prepare(self):
        """inventory, plan, preflight, backup and rehearse through the CLI; returns the two receipt paths."""
        inv = json.loads(self.cli("inventory", "--root", str(self.home), expect=0).stdout)
        self.assertTrue(all(inv["databases"][c]["exists"] for c in inv["databases"]), inv["databases"])
        plan = json.loads(self.cli("plan", "--root", str(self.home), expect=0).stdout)
        self.assertEqual([s["component"] for s in plan["steps"]], ORDER)
        self.assertEqual(plan["total_applications"], INCREMENTS)
        self.assertEqual(plan["problems"], [])
        pre = json.loads(self.cli("preflight", "--root", str(self.home), expect=0).stdout)
        self.assertTrue(pre["ok"], pre)
        self.cli("backup", "--root", str(self.home), "--out", str(self.backup), "--authorize", self.rev, expect=0)
        self.copies.mkdir()
        for c in ORDER:
            shutil.copyfile(self.backup / (c + ".sqlite"), self.copies / (c + ".sqlite"))
        self.rehearse_out = self.cli("rehearse", "--root", str(self.home), "--copies", str(self.copies), "--authorize", self.rev, "--state-dir", str(self.state), expect=0).stdout
        bk, rh = self.backup / "backup-receipt.json", self.copies / "rehearsal-receipt.json"
        self.assertTrue(bk.exists() and rh.exists())
        return bk, rh

    def apply_args(self, bk, rh):
        return ["apply"] + self.common() + ["--authorize", self.rev, "--backup-receipt", str(bk), "--rehearsal-receipt", str(rh)]

    def journal(self):
        p = self.state / "migration-journal.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []

    def assert_complete(self, bk, rh):
        self.assertEqual(self.versions(), TARGETS)
        v = self.cli("verify", "--root", str(self.home), "--state-dir", str(self.state), "--backup-receipt", str(bk), "--rehearsal-receipt", str(rh), expect=0)
        self.assertTrue(json.loads(v.stdout)["ok"])
        ev = [e["event"] for e in self.journal()]
        self.assertIn("MIGRATION_START", ev)
        self.assertIn("MIGRATION_COMPLETE", ev)
        self.assertFalse((self.state / "in-progress.json").exists())
        self.assertFalse(list(self.state.glob("authorizations*")) and any(p.is_file() for p in self.state.glob("authorizations*/*")), "no authorisation may survive")

    # --- tests --------------------------------------------------------------------------------------------------------------------------------------------------------------
    def test_full_sequence_reaches_every_target_and_writes_receipts_and_journal(self):
        bk, rh = self.prepare()
        self.assertEqual(self.versions(), {c: BASELINES[c][1] for c in ORDER}, "nothing is migrated before apply")
        self.cli(*self.apply_args(bk, rh), expect=0)
        self.assert_complete(bk, rh)
        j = self.journal()
        start = next(e for e in j if e["event"] == "MIGRATION_START")
        # the exact production failure: these are the verified receipt digests that apply could not read
        self.assertEqual(start["backup_receipt"], json.loads(bk.read_text())["receipt_digest"])
        self.assertEqual(start["rehearsal_receipt"], json.loads(rh.read_text())["receipt_digest"])
        self.assertEqual([e["component"] for e in j if e["event"] == "COMPLETE"], ORDER)
        self.assertEqual(sum(1 for e in j if e["event"] == "START"), 6)
        receipts = list(self.state.glob("migration-receipt-*.json"))
        self.assertEqual(len(receipts), 1)
        body = json.loads(receipts[0].read_text())
        self.assertEqual(body["receipt"], "migration")
        self.assertEqual(sum(s["applications"] for s in body["steps"]), INCREMENTS)
        self.assertTrue(all(body["preservation"][c]["problems"] == [] for c in ORDER))
        self.assertEqual(self.o.load_receipt(str(receipts[0]), "migration")["receipt_digest"], body["receipt_digest"])
        self.assertEqual([e for e in j if e["event"] == "MIGRATION_COMPLETE"][0]["receipt"], body["receipt_digest"])

    def interrupted(self, point):
        bk, rh = self.prepare()
        r = self.cli(*self.apply_args(bk, rh), kill=point)
        self.assertEqual(r.returncode, 137, (r.stdout[-800:], r.stderr[-800:]))
        self.assertTrue((self.state / "in-progress.json").exists(), "the marker must survive a kill")
        blind = self.cli(*self.apply_args(bk, rh))
        self.assertNotEqual(blind.returncode, 0, "a blind retry must be refused")
        self.assertIn("recover", blind.stdout + blind.stderr)
        rep = json.loads(self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), expect=0).stdout)
        self.assertTrue(rep["interrupted"])
        self.assertTrue(all(c["consistent"] for c in rep["components"].values()), rep)
        self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), "--clear", "--authorize", self.rev, expect=0)
        self.assertFalse((self.state / "in-progress.json").exists())
        self.cli(*self.apply_args(bk, rh), expect=0)
        self.assert_complete(bk, rh)
        return rep

    def test_the_order_is_the_single_authoritative_one_everywhere(self):
        self.assertEqual(list(self.o.MIGRATION_ORDER), ORDER)
        self.assertEqual([n for n, e in self.o.REGISTRY.items() if e["kind"] != "none"], ORDER)
        shuffled = dict(reversed(list(self.o.gather(str(self.home), None).items())))          # rows in the WRONG order
        self.assertEqual([s["component"] for s in self.o.plan(shuffled)], ORDER)
        bk, rh = self.prepare()
        self.assertEqual([l.split()[0] for l in self.rehearse_out.splitlines() if "rehearsal" in l], ORDER)   # rehearsal
        self.cli(*self.apply_args(bk, rh), expect=0)
        j = self.journal()
        self.assertEqual([e["component"] for e in j if e["event"] == "START"], ORDER)            # application
        self.assertEqual([e["component"] for e in j if e["event"] == "COMPLETE"], ORDER)
        body = json.loads(next(self.state.glob("migration-receipt-*.json")).read_text())
        self.assertEqual([s["component"] for s in body["steps"]], ORDER)                         # migration receipt

    def test_kill_before_the_first_migration(self):
        rep = self.interrupted("before:1")
        self.assertEqual([c["version"] for c in rep["components"].values()], [BASELINES[c][1] for c in ORDER])

    def test_kill_between_migrations(self):
        rep = self.interrupted("after:3")
        vs = {c: rep["components"][c]["version"] for c in ORDER}
        self.assertEqual([vs[c] for c in ORDER[:3]], [TARGETS[c] for c in ORDER[:3]])
        self.assertEqual([vs[c] for c in ORDER[3:]], [BASELINES[c][1] for c in ORDER[3:]])

    def test_kill_after_the_final_migration(self):
        rep = self.interrupted("after:6")
        self.assertEqual({c: rep["components"][c]["version"] for c in ORDER}, TARGETS)

    def finish_then_die_before_marker_removal(self, bk, rh):
        """Runs apply to completion, then puts the marker back exactly as a kill between `write receipt + journal` and `unlink marker` would leave it."""
        self.cli(*self.apply_args(bk, rh), expect=0)
        receipt = next(self.state.glob("migration-receipt-*.json"))
        mid = json.loads(receipt.read_text())["migration_id"]
        steps = json.loads(receipt.read_text())["steps"]
        (self.state / "in-progress.json").write_text(json.dumps(dict(migration_id=mid, revision=self.rev, steps=steps, final_backup="d", started="t")))
        return receipt, mid

    def test_completion_recorded_but_marker_remains_is_cleared_safely(self):
        bk, rh = self.prepare()
        receipt, mid = self.finish_then_die_before_marker_removal(bk, rh)
        ev = [e["event"] for e in self.journal()]
        before = ev.count("MIGRATION_COMPLETE")
        rep = json.loads(self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), expect=0).stdout)
        self.assertTrue(rep["completed"] and rep["completion_journalled"])
        # the engines may have written since: that is not a reason to refuse once completion is proven
        db = sqlite3.connect(self.paths["leverage"])
        t = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'leverage_%'")][0]
        db.execute("PRAGMA foreign_keys=OFF")
        cols = [r[1] for r in db.execute('PRAGMA table_info("%s")' % t)]
        try:
            db.execute('INSERT INTO "%s"(%s) VALUES(%s)' % (t, ",".join(cols[:1]), "999999"))
        except sqlite3.Error:
            pass
        db.commit()
        db.close()
        self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), "--clear", "--authorize", self.rev, expect=0)
        self.assertFalse((self.state / "in-progress.json").exists())
        self.assertEqual([e["event"] for e in self.journal()].count("MIGRATION_COMPLETE"), before, "completion is not journalled twice")
        self.assertEqual(self.versions(), TARGETS)

    def test_receipt_written_but_journal_line_missing_is_completed_on_recovery(self):
        bk, rh = self.prepare()
        receipt, mid = self.finish_then_die_before_marker_removal(bk, rh)
        jp = self.state / "migration-journal.jsonl"
        kept = [l for l in jp.read_text().splitlines() if '"MIGRATION_COMPLETE"' not in l]      # the kill came between the receipt and the journal event
        jp.write_text("\n".join(kept) + "\n")
        rep = json.loads(self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), expect=0).stdout)
        self.assertTrue(rep["completed"] and not rep["completion_journalled"])
        self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), "--clear", "--authorize", self.rev, expect=0)
        ev = self.journal()
        self.assertTrue(any(e["event"] == "MIGRATION_COMPLETE" and e.get("recovered") for e in ev))
        self.assertFalse((self.state / "in-progress.json").exists())

    def test_a_damaged_completion_receipt_does_not_count_as_completion(self):
        bk, rh = self.prepare()
        receipt, mid = self.finish_then_die_before_marker_removal(bk, rh)
        body = json.loads(receipt.read_text())
        body["revision"] = "e" * 40
        receipt.write_text(json.dumps(body))
        rep = json.loads(self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), expect=0).stdout)
        self.assertNotIn("completed", rep)                       # falls back to the backup comparison instead of trusting the forged receipt

    def test_the_marker_is_removed_only_after_the_receipt_and_the_journal_event_exist(self):
        bk, rh = self.prepare()
        r = self.cli(*self.apply_args(bk, rh), kill="marker")                                     # kill exactly when the marker would be unlinked
        self.assertEqual(r.returncode, 137)
        self.assertTrue((self.state / "in-progress.json").exists())
        receipt = next(self.state.glob("migration-receipt-*.json"))
        self.assertEqual(self.o.load_receipt(str(receipt), "migration")["receipt"], "migration")
        self.assertIn("MIGRATION_COMPLETE", [e["event"] for e in self.journal()])
        self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), "--clear", "--authorize", self.rev, expect=0)
        self.assertFalse((self.state / "in-progress.json").exists())
        self.assertEqual(self.versions(), TARGETS)

    def test_recover_refuses_after_a_kill_when_research_data_changed(self):
        bk, rh = self.prepare()
        self.cli(*self.apply_args(bk, rh), kill="after:1")
        first = ORDER[0]                                                  # migrated before the kill
        db = sqlite3.connect(self.paths[first])
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name != 'schema_migrations'")]
        victim = next(x for x in tables if db.execute('SELECT count(*) FROM "%s"' % x).fetchone()[0])
        db.execute('DELETE FROM "%s"' % victim)
        db.commit()
        db.close()
        r = self.cli("recover", "--root", str(self.home), "--state-dir", str(self.state), "--clear", "--authorize", self.rev)
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue((self.state / "in-progress.json").exists())

    def test_a_tampered_receipt_is_refused_before_anything_changes(self):
        bk, rh = self.prepare()
        body = json.loads(rh.read_text())
        body["revision"] = "f" * 40                                  # body changed, digest not recomputed
        rh.write_text(json.dumps(body))
        r = self.cli(*self.apply_args(bk, rh))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.versions(), {c: BASELINES[c][1] for c in ORDER})
        self.assertFalse((self.state / "in-progress.json").exists())

    def test_a_receipt_without_a_digest_is_refused(self):
        bk, rh = self.prepare()
        body = json.loads(rh.read_text())
        del body["receipt_digest"]
        rh.write_text(json.dumps(body))
        r = self.cli(*self.apply_args(bk, rh))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.versions(), {c: BASELINES[c][1] for c in ORDER})


class PackagedLayout(EndToEnd):
    """The same sequence from a packaged release (manifest/build-manifest.json, deployment/ + research/), not a Git checkout."""
    mode = "package"


class ReceiptLoading(unittest.TestCase):
    """The exact production failure, without a filesystem layout: the loaded receipt must still carry the digest that was verified."""

    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.o = load_orchestrator()
        self.p = os.path.join(self.t.name, "r.json")

    def test_load_receipt_keeps_the_verified_digest(self):
        written = self.o.write_receipt(self.p, dict(receipt="backup", revision="a" * 40, items={}))
        loaded = self.o.load_receipt(self.p, "backup")
        self.assertEqual(loaded["receipt_digest"], written["receipt_digest"])
        self.assertEqual(loaded["revision"], "a" * 40)
        loaded["receipt_digest"]                                         # what cmd_apply reads for MIGRATION_START (was KeyError)

    def test_integrity_and_kind_checks_are_unchanged(self):
        self.o.write_receipt(self.p, dict(receipt="backup", revision="a" * 40))
        with self.assertRaises(SystemExit):
            self.o.load_receipt(self.p, "rehearsal")                     # wrong kind
        raw = json.loads(Path(self.p).read_text())
        raw["revision"] = "b" * 40
        Path(self.p).write_text(json.dumps(raw))
        with self.assertRaises(SystemExit):
            self.o.load_receipt(self.p, "backup")                        # tampered body
        raw["receipt_digest"] = None
        Path(self.p).write_text(json.dumps(raw))
        with self.assertRaises(SystemExit):
            self.o.load_receipt(self.p, "backup")                        # no digest
        Path(self.p).write_text(json.dumps(dict(receipt="backup")))
        with self.assertRaises(SystemExit):
            self.o.load_receipt(self.p, "backup")

    def test_every_caller_gets_a_receipt_that_round_trips(self):
        written = self.o.write_receipt(self.p, dict(receipt="rehearsal", revision="c" * 40, components={}))
        a = self.o.load_receipt(self.p, "rehearsal")
        b = self.o.load_receipt(self.p, "rehearsal")                     # loading twice must not depend on mutation of a shared object
        self.assertEqual(a, b)
        self.assertEqual(a["receipt_digest"], written["receipt_digest"])


if __name__ == "__main__":
    unittest.main()
