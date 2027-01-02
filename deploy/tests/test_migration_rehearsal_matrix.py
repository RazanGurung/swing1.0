"""Rehearsal matrix: every engine, migrated from EVERY historical schema version to the release target through the coordinator's real authorised path, then judged by the row-level preservation
verifier against the exact expected migration identifiers. Temporary databases only; nothing here touches a production database or Ubuntu."""
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from orchestrator_support import ENGINES, REPO, load_engine, load_orchestrator, migrations_upto

REV = "0123456789abcdef0123456789abcdef01234567"


def seed(path):
    """Inserts one synthetic row into every table that accepts it. Returns (seeded, unseeded) table names."""
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys=OFF")
    seeded, unseeded = [], []
    for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT IN ('schema_migrations')").fetchall():
        cols = db.execute('PRAGMA table_info("%s")' % t).fetchall()
        vals = []
        for cid, name, typ, notnull, dflt, pk in cols:
            typ = (typ or "").upper()
            vals.append(7 if ("INT" in typ or pk) else 1.5 if ("REAL" in typ or "FLOA" in typ or "NUM" in typ) else "seed-" + name)
        try:
            db.execute('INSERT INTO "%s" VALUES(%s)' % (t, ",".join("?" * len(vals))), vals)
            seeded.append(t)
        except sqlite3.Error:
            unseeded.append(t)
    db.commit()
    db.close()
    return seeded, unseeded


class Matrix(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.tmp = Path(self.t.name)
        self.state = self.tmp / "state"
        self.o = load_orchestrator()
        self.cases = []

    def build(self, key, version, name):
        mod, opener, takes_now, comp = load_engine(key)
        path = self.tmp / name
        with mock.patch.object(mod, "MIGRATIONS", migrations_upto(mod, version)):
            db = opener(path)
            mod.migrate(db, 1_800_000_000_000) if takes_now else mod.migrate(db)
            db.close()
        return mod, comp, path

    def component(self, key):
        return {"promotion": "promotion", "fusion": "fusion", "decision-evaluation": "decision-evaluation", "leverage": "leverage", "rehabilitation": "rehabilitation"}[key]

    def run_case(self, key, frm, component=None):
        mod, comp, path = self.build(key, frm, "%s-%d.db" % (key, frm))
        name = component or self.component(key)
        e = self.o.REGISTRY[name]
        target = e["target"]
        seeded, unseeded = seed(path)
        pre = str(path) + ".pre"
        shutil.copyfile(path, pre)
        fk_before = self.o.schema_info(pre)["foreign_key_violations"]     # synthetic seed rows do not satisfy foreign keys; the migration must not ADD violations
        res = self.o.run_migration(name, e, str(path), str(REPO), str(self.state), REV, frm, target, "package", "pkg", "matrix-%s-%d" % (name, frm), "rehearse")
        self.assertEqual(res.returncode, 0, (name, frm, res.stderr[-500:]))
        self.assertEqual(self.o.version(str(path), e["mech"]), target)
        exp = list(range(frm + 1, target + 1)) if e["mech"] == "schema_migrations" else None
        report = {}
        bad = self.o.preservation_problems(name, pre, str(path), expected_versions=exp, report=report)
        self.assertEqual(bad, [], (name, frm, bad))
        info = self.o.schema_info(str(path))
        self.assertEqual(info["integrity"], "ok")
        self.assertLessEqual(info["foreign_key_violations"], fk_before)
        self.assertTrue(seeded, "nothing could be seeded for %s v%d, so preservation was not exercised" % (name, frm))
        return name, frm, target, seeded, unseeded, path, pre, e

    def test_every_historical_start_reaches_target_with_data_preserved(self):
        reg = self.o.REGISTRY
        count = 0
        for key in ENGINES:
            comp = self.component(key)
            target = reg[comp]["target"]
            for frm in range(1, target):
                with self.subTest(engine=key, start=frm):
                    self.run_case(key, frm)
                    count += 1
        self.assertGreaterEqual(count, 20)          # the 20 production applications are a subset of these starts

    def test_sandbox_promotion_from_its_baseline(self):
        self.run_case("promotion", 6, component="promotion-sandbox")

    def test_unexpected_metadata_insertion_fails_verification(self):
        name, frm, target, seeded, unseeded, path, pre, e = self.run_case("fusion", 3)
        db = sqlite3.connect(path)
        db.execute("INSERT INTO schema_migrations VALUES(99, 1)")
        db.commit(); db.close()
        bad = self.o.preservation_problems(name, pre, str(path), expected_versions=list(range(frm + 1, target + 1)))
        self.assertIn("UNEXPECTED_METADATA_INSERTION", [b[1] for b in bad])

    def test_a_missing_expected_migration_record_fails_verification(self):
        name, frm, target, seeded, unseeded, path, pre, e = self.run_case("fusion", 3)
        db = sqlite3.connect(path)
        db.execute("DROP TRIGGER IF EXISTS schema_migrations_no_delete")
        db.execute("DELETE FROM schema_migrations WHERE version=8")
        db.commit(); db.close()
        bad = self.o.preservation_problems(name, pre, str(path), expected_versions=list(range(frm + 1, target + 1)))
        self.assertIn("EXPECTED_MIGRATION_NOT_RECORDED", [b[1] for b in bad])

    def test_an_altered_earlier_research_row_fails_verification(self):
        name, frm, target, seeded, unseeded, path, pre, e = self.run_case("fusion", 3)
        t = seeded[0]
        db = sqlite3.connect(path)
        cols = [r[1] for r in db.execute('PRAGMA table_info("%s")' % t)]
        for tr in [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")]:
            db.execute('DROP TRIGGER "%s"' % tr)
        db.execute('UPDATE "%s" SET "%s"=?' % (t, cols[-1]), ("tampered",))
        db.commit(); db.close()
        bad = self.o.preservation_problems(name, pre, str(path), expected_versions=list(range(frm + 1, target + 1)))
        self.assertIn("ROWS_LOST_OR_CHANGED", [b[1] for b in bad])

    def test_table_checksums_are_reported_and_stable(self):
        name, frm, target, seeded, unseeded, path, pre, e = self.run_case("leverage", 1)
        r1, r2 = {}, {}
        self.o.preservation_problems(name, pre, str(path), expected_versions=[2], report=r1)
        self.o.preservation_problems(name, pre, str(path), expected_versions=[2], report=r2)
        self.assertEqual(r1, r2)
        for t in seeded:
            self.assertEqual(r1[t]["before_sha256"], r1[t]["after_sha256"], t)

    def test_the_five_previously_rejected_receipts_are_resolved(self):
        """The production baselines (fusion 3, decision-evaluation 2, rehabilitation 1, promotion 1, promotion-sandbox 6, leverage 1). The RELEASE-CANDIDATE rule compared raw row counts of every table;
        the migration-bookkeeping table always grows, so it rejected exactly the components that keep one. The repaired verifier accepts all six."""
        baselines = [("fusion", "fusion", 3), ("decision-evaluation", "decision-evaluation", 2), ("rehabilitation", "rehabilitation", 1),
                     ("promotion", "promotion", 1), ("promotion", "promotion-sandbox", 6), ("leverage", "leverage", 1)]
        legacy_rejected, repaired_rejected = [], []
        for key, comp, frm in baselines:
            with self.subTest(component=comp):
                name, _, target, seeded, unseeded, path, pre, e = self.run_case(key, frm, component=comp)
                b, a = self.o.schema_info(pre), self.o.schema_info(str(path))
                if not all(b["counts"][t] == a["counts"].get(t) for t in b["tables"]):       # the old rule, verbatim
                    legacy_rejected.append(comp)
                exp = list(range(frm + 1, target + 1)) if e["mech"] == "schema_migrations" else None
                if self.o.preservation_problems(comp, pre, str(path), expected_versions=exp):
                    repaired_rejected.append(comp)
        self.assertEqual(sorted(legacy_rejected), ["decision-evaluation", "fusion", "leverage", "promotion", "promotion-sandbox"])
        self.assertEqual(repaired_rejected, [])


if __name__ == "__main__":
    unittest.main()
