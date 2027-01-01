"""Migration-session authorisation, exercised against the REAL engine guards (_pending_guard in all five database modules) with authorisations produced by the coordinator's own create_authorization().
Every test uses temporary databases and a private temporary state directory. WRITTEN, NOT RUN under the testing freeze."""
import contextlib
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from orchestrator_support import ENGINES, REPO, load_engine, load_orchestrator, migrations_upto

REV = "0123456789abcdef0123456789abcdef01234567"
OTHER_REV = "fedcba9876543210fedcba9876543210fedcba98"
NOW = 1_800_000_000_000


@contextlib.contextmanager
def env(add):
    saved = {k: os.environ.get(k) for k in ("JEV_MIGRATION_SESSION", "JEV_MIGRATION_SESSION_FILE")}
    for k in saved:
        os.environ.pop(k, None)
    os.environ.update(add)
    try:
        yield
    finally:
        for k, v in saved.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.tmp = Path(self.t.name)
        self.state = self.tmp / "state"
        self.o = load_orchestrator()
        self.opened = []
        self.addCleanup(lambda: [d.close() for d in self.opened])

    def migrate(self, mod, db, takes_now):
        return mod.migrate(db, NOW) if takes_now else mod.migrate(db)

    def old(self, key, name="x.db", behind=1):
        """A database as the previous release left it: opened and migrated with the last `behind` migrations removed. A fresh empty database may always be initialised, so no authorisation is needed here."""
        mod, opener, takes_now, comp = load_engine(key)
        path = self.tmp / name
        target = len(mod.MIGRATIONS)
        with mock.patch.object(mod, "MIGRATIONS", migrations_upto(mod, target - behind)):
            db = opener(path)
            self.migrate(mod, db, takes_now)
        self.opened.append(db)
        return mod, opener, takes_now, comp, path, db, target - behind, target

    def version(self, mod, db):
        return mod.schema_version(db) if hasattr(mod, "schema_version") else max(r[0] for r in db.execute("SELECT version FROM schema_migrations"))

    def authorise(self, mod, path, comp, frm, to, revision=REV, package="pkg-identity", module_file=None, migration_id="t-1", purpose="rehearse", mode="package"):
        add, files = self.o.create_authorization(str(self.state), comp, str(path), frm, to, revision, package, mode, module_file or mod.__file__, migration_id, purpose)
        self.addCleanup(self.o.discard, files)
        return add, files

    def rewrite_session(self, add, **changes):
        p = Path(add["JEV_MIGRATION_SESSION_FILE"])
        s = json.loads(p.read_text())
        s.update(changes)
        p.write_text(json.dumps(s))

    def refused(self, mod, db, takes_now):
        with self.assertRaises(RuntimeError) as e:
            self.migrate(mod, db, takes_now)
        self.assertIn("MAINTENANCE_REQUIRED", str(e.exception))


class Authorisation(Base):
    def each(self):
        for key in ENGINES:
            with self.subTest(engine=key):
                yield key

    def test_a_correctly_authorised_migration_applies(self):                                      # 15
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, _ = self.authorise(mod, path, comp, frm, to)
            with env(add):
                self.migrate(mod, db, takes_now)
            self.assertEqual(self.version(mod, db), to)

    def test_a_direct_migration_is_refused_and_changes_nothing(self):                             # 16 38 40-44 (records untouched)
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            before = db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
            with env({}):
                self.refused(mod, db, takes_now)
            self.assertEqual((self.version(mod, db), db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]), (frm, before))
            self.assertTrue(Path(str(path) + ".maintenance-required").is_file())

    def test_a_wrong_or_arbitrary_revision_is_refused(self):                                      # 17 18
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            with self.assertRaises(SystemExit):                                                   # the coordinator will not even create one
                self.authorise(mod, path, comp, frm, to, revision="abc")
            add, _ = self.authorise(mod, path, comp, frm, to)
            self.rewrite_session(add, revision=OTHER_REV)                                         # a well-formed but different revision
            with env(add):
                self.refused(mod, db, takes_now)
            self.rewrite_session(add, revision="not-a-revision")
            with env(add):
                self.refused(mod, db, takes_now)

    def test_a_wrong_package_identity_is_refused(self):                                           # 19
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, _ = self.authorise(mod, path, comp, frm, to)
            self.rewrite_session(add, package_identity="another-package")
            with env(add):
                self.refused(mod, db, takes_now)

    def test_a_wrong_migration_definition_is_refused(self):                                       # 20
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            other = self.tmp / "another_module.py"
            other.write_text("# a different migration definition\n")
            add, _ = self.authorise(mod, path, comp, frm, to, module_file=str(other))
            with env(add):
                self.refused(mod, db, takes_now)

    def test_a_wrong_component_is_refused(self):                                                  # 21
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, _ = self.authorise(mod, path, "economics", frm, to)
            with env(add):
                self.refused(mod, db, takes_now)

    def test_a_wrong_database_path_or_unrelated_database_is_refused(self):                        # 22 32
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            _, _, _, _, path2, db2, _, _ = self.old(key, key + "-other.db")
            add, _ = self.authorise(mod, path, comp, frm, to)
            with env(add):
                self.refused(mod, db2, takes_now)
                self.migrate(mod, db, takes_now)                                                   # it still opens the database it was made for
            self.assertEqual(self.version(mod, db), to)

    def test_a_replaced_database_file_is_refused(self):                                           # 23 50
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, _ = self.authorise(mod, path, comp, frm, to)
            db.close()
            self.opened.remove(db)
            copy = self.tmp / (key + ".copy")
            shutil.copyfile(path, copy)
            os.replace(copy, path)                                                                # same path and content, different inode
            with env(add):
                try:
                    db = opener(path)                                                              # some engines migrate while opening
                except RuntimeError as e:
                    self.assertIn("MAINTENANCE_REQUIRED", str(e))
                    continue
                self.opened.append(db)
                self.refused(mod, db, takes_now)

    def test_a_wrong_source_or_target_version_is_refused(self):                                   # 24 25
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            for bad in ((frm + 1, to), (frm, to + 1)):
                add, _ = self.authorise(mod, path, comp, bad[0], bad[1], migration_id="t-%s-%s" % bad)
                with env(add):
                    self.refused(mod, db, takes_now)

    def test_expired_missing_and_malformed_sessions_are_refused(self):                            # 26 27 28
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, _ = self.authorise(mod, path, comp, frm, to)
            self.rewrite_session(add, expires=time.time() - 1)
            with env(add):
                self.refused(mod, db, takes_now)
            with env({}):
                self.refused(mod, db, takes_now)
            Path(add["JEV_MIGRATION_SESSION_FILE"]).write_text("{not json")
            with env(add):
                self.refused(mod, db, takes_now)

    def test_a_copied_session_and_a_foreign_token_are_refused(self):                              # 29
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, _ = self.authorise(mod, path, comp, frm, to)
            elsewhere = self.tmp / ("copy-" + key)
            elsewhere.mkdir()
            shutil.copy(add["JEV_MIGRATION_SESSION_FILE"], elsewhere / "session.json")            # the context file and the journal are not with it
            with env(dict(add, JEV_MIGRATION_SESSION_FILE=str(elsewhere / "session.json"))):
                self.refused(mod, db, takes_now)
            with env(dict(add, JEV_MIGRATION_SESSION="0" * 32)):
                self.refused(mod, db, takes_now)

    def test_a_session_is_unusable_after_completion_and_after_an_interruption_sweep(self):        # 30 31
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, files = self.authorise(mod, path, comp, frm, to)
            self.o.discard(files)                                                                  # what the coordinator does when the step ends
            with env(add):
                self.refused(mod, db, takes_now)
            add, files = self.authorise(mod, path, comp, frm, to, migration_id="t-again")
            for f in files:
                os.utime(f, (time.time() - 7200, time.time() - 7200))                              # left behind by an interrupted coordinator
            self.o.sweep_authorizations(str(self.state))
            self.assertFalse(any(Path(f).exists() for f in files))

    def test_a_tampered_context_is_refused(self):                                                 # 29 (copied or edited operation)
        for key in self.each():
            mod, opener, takes_now, comp, path, db, frm, to = self.old(key, key + ".db")
            add, files = self.authorise(mod, path, comp, frm, to)
            ctx = Path(files[0])
            c = json.loads(ctx.read_text())
            c["revision"] = OTHER_REV
            ctx.write_text(json.dumps(c, sort_keys=True))
            with env(add):
                self.refused(mod, db, takes_now)

    def test_a_production_promotion_session_does_not_open_the_sandbox_and_the_reverse(self):       # 33 34
        mod, opener, takes_now, comp, prod_path, prod, frm, to = self.old("promotion", "production.db")
        _, _, _, _, sb_path, sandbox, _, _ = self.old("promotion", "sandbox.db")
        add, _ = self.authorise(mod, prod_path, "promotion", frm, to)
        with env(add):
            self.refused(mod, sandbox, True)
        add, _ = self.authorise(mod, sb_path, "promotion-sandbox", frm, to, migration_id="t-sb")
        with env(add):
            self.refused(mod, prod, True)
            self.migrate(mod, sandbox, True)
        self.assertEqual((self.version(mod, sandbox), self.version(mod, prod)), (to, frm))

    def test_an_unversioned_database_with_tables_is_refused(self):                                # 2.7 malformed
        for key in self.each():
            mod, opener, takes_now, comp = load_engine(key)
            path = self.tmp / (key + "-unversioned.db")
            import sqlite3
            raw = sqlite3.connect(path)
            raw.execute("CREATE TABLE something(x INTEGER)")
            raw.commit()
            raw.close()
            with env({}):
                try:
                    db = opener(path)
                except RuntimeError as e:
                    self.assertIn("MAINTENANCE_REQUIRED", str(e))
                    continue
                self.opened.append(db)
                self.refused(mod, db, takes_now)

    def test_current_schema_fresh_initialisation_and_reads_need_no_authorisation(self):           # 35 36 37 39
        for key in self.each():
            mod, opener, takes_now, comp = load_engine(key)
            db = opener(self.tmp / (key + "-fresh.db"))
            self.opened.append(db)
            with env({}):
                self.migrate(mod, db, takes_now)                                                   # fresh empty database
                before = db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
                self.migrate(mod, db, takes_now)                                                   # already current: idempotent
                self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0], before)
            self.opened.append(opener(self.tmp / (key + "-fresh.db")))                              # an ordinary open of a current database never migrates


class CoordinatorCleanup(Base):
    def test_a_failed_step_leaves_no_authorisation_behind(self):                                   # 47
        mod, opener, takes_now, comp, path, db, frm, to = self.old("rehabilitation", "r.db")
        src_root = str(REPO)
        with mock.patch.object(self.o, "apply_one", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.o.run_migration("rehabilitation", self.o.REGISTRY["rehabilitation"], str(path), src_root, str(self.state), REV, frm, to, "package", "pkg", "t-fail", "rehearse")
        left = [p.name for p in self.state.glob("*") if p.name.startswith(("session-", "context-"))]
        self.assertEqual(left, [])
        events = [json.loads(l) for l in (self.state / "migration-journal.jsonl").read_text().splitlines()]
        self.assertTrue(any(e["event"] == "STEP_AUTHORIZED" and e["migration_id"] == "t-fail" for e in events))      # 46 the journal records what was authorised
        self.assertNotIn("token", json.dumps(events))                                              # secrets are never journaled

    def test_session_files_are_private_and_exclusive(self):
        mod, opener, takes_now, comp, path, db, frm, to = self.old("rehabilitation", "r.db")
        add, files = self.authorise(mod, path, comp, frm, to)
        if os.name != "nt":                                                                     # POSIX permission bits are not meaningful on Windows
            for f in files:
                self.assertEqual(os.stat(f).st_mode & 0o077, 0)
        with self.assertRaises(FileExistsError):
            self.o._write_new(files[0], b"{}")


if __name__ == "__main__":
    unittest.main()
