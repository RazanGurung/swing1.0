"""`apply` must run the same protected-record verification as `rehearse`, against the final consistent pre-migration backup, before it records success; and `recover` must not clear a database
that sits at its target version but whose research data differs from that backup. Temporary databases only; nothing here touches a production database or Ubuntu."""
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

from orchestrator_support import REPO, load_engine, load_orchestrator, migrations_upto
from test_migration_rehearsal_matrix import REV, seed


class ApplyPreservation(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.tmp = Path(self.t.name)
        self.state = self.tmp / "state"
        self.o = load_orchestrator()
        mod, opener, takes_now, _ = load_engine("fusion")
        self.path = self.tmp / "fusion.db"
        with mock.patch.object(mod, "MIGRATIONS", migrations_upto(mod, 3)):
            db = opener(self.path)
            mod.migrate(db, 1_800_000_000_000)
            db.close()
        self.seeded, _ = seed(self.path)
        self.e = self.o.REGISTRY["fusion"]
        self.step = dict(component="fusion", path=str(self.path), from_version=3, to_version=self.e["target"])
        self.backup = self.tmp / "final-backup-m1"
        self.backup.mkdir()
        self.bfile = str(self.backup / "fusion.sqlite")
        src = sqlite3.connect(self.path)
        dst = sqlite3.connect(self.bfile)
        src.backup(dst)
        src.close()
        dst.close()
        self.migrate()

    def migrate(self):
        res = self.o.run_migration("fusion", self.e, str(self.path), str(REPO), str(self.state), REV, 3, self.e["target"], "package", "pkg", "m1", "apply")
        self.assertEqual(res.returncode, 0, res.stderr[-400:])

    def tamper_row(self):
        t = self.seeded[0]
        db = sqlite3.connect(self.path)
        db.execute('DELETE FROM "%s" WHERE rowid=(SELECT min(rowid) FROM "%s")' % (t, t))
        db.commit()
        db.close()
        return t

    def test_a_clean_migration_passes_and_reports_checksums(self):
        bad, rep, exp = self.o.verify_applied("fusion", self.e, self.step, self.bfile)
        self.assertEqual(bad, [])
        self.assertEqual(exp, list(range(4, self.e["target"] + 1)))
        self.assertTrue(rep and all("before_sha256" in v for v in rep.values()))

    def test_a_changed_research_row_is_reported(self):
        t = self.tamper_row()
        bad, _, _ = self.o.verify_applied("fusion", self.e, self.step, self.bfile)
        self.assertIn((t, "ROWS_LOST_OR_CHANGED"), [(b[0], b[1]) for b in bad])

    def test_an_unexpected_metadata_insertion_is_reported(self):
        db = sqlite3.connect(self.path)
        cols = [r[1] for r in db.execute("PRAGMA table_info(schema_migrations)")]
        db.execute("INSERT INTO schema_migrations(%s) VALUES(%s)" % (",".join(cols), ",".join(["999"] + ["'x'"] * (len(cols) - 1))))
        db.commit()
        db.close()
        bad, _, _ = self.o.verify_applied("fusion", self.e, self.step, self.bfile)
        self.assertIn("UNEXPECTED_METADATA_INSERTION", [b[1] for b in bad])

    def recover(self, clear=True):
        self.state.mkdir(exist_ok=True)
        (self.state / "final-backup-m1").mkdir(exist_ok=True)
        shutil.copyfile(self.bfile, str(self.state / "final-backup-m1" / "fusion.sqlite"))
        (self.state / "in-progress.json").write_text(json.dumps(dict(migration_id="m1", revision=REV, steps=[self.step], final_backup="d", started="t")))
        rows = {"fusion": dict(path=str(self.path), exists=True, version=self.o.version(str(self.path), self.e["mech"]))}
        with mock.patch.object(self.o, "release_integrity", return_value=(REV, "package")):
            return self.o.cmd_recover(Namespace(clear=clear, authorize="x"), rows, str(REPO), str(self.state))

    def test_recover_refuses_to_clear_a_database_whose_data_changed(self):
        self.tamper_row()
        with self.assertRaises(SystemExit):
            self.recover()
        self.assertTrue((self.state / "in-progress.json").exists(), "the marker must stay so activation and a blind retry stay blocked")

    def test_recover_clears_an_intact_database(self):
        self.assertEqual(self.recover(), 0)
        self.assertFalse((self.state / "in-progress.json").exists())


if __name__ == "__main__":
    unittest.main()
