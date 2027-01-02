"""Launcher and lock resolution of the migration coordinator against a temporary INSTALLATION_ROOT laid out like production (<engine>/current -> releases/<v>, locks/, correction-shadow-f43e4ce/own.lock).
The repository's own research/ubuntu/<engine>/launch.sh files are never consulted. WRITTEN, NOT RUN under the testing freeze. Requires POSIX symlinks and flock."""
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from orchestrator_support import REPO, load_orchestrator

POSIX = sys.platform != "win32" and hasattr(os, "symlink")
ENGINE_DIRS = {"fusion": "fusion-lab", "decision-evaluation": "decision-evaluation", "rehabilitation": "rehabilitation-lab", "promotion": "promotion-lab", "leverage": "leverage-lab"}
FD = {"rehabilitation": 9}
GOOD = '#!/bin/sh\n# comment\nroot=$HOME/{d}\nexec {fd}>"$root/locks/launch.lock"\nflock -n {fd} || {{ echo busy; exit 0; }}\n'


def build(root, version="v1"):
    for key, d in ENGINE_DIRS.items():
        rel = root / d / "releases" / version
        rel.mkdir(parents=True, exist_ok=True)
        (rel / "launch.sh").write_text(GOOD.format(d=d, fd=FD.get(key, 8)))
        (root / d / "locks").mkdir(exist_ok=True)
        (root / d / "locks" / "launch.lock").write_text("")
        cur = root / d / "current"
        if cur.is_symlink():
            cur.unlink()
        os.symlink(Path("releases") / version, cur)
    sb = root / "correction-shadow-f43e4ce"
    sb.mkdir(exist_ok=True)
    (sb / "run").write_text('#!/bin/bash\ncd "$HOME/correction-shadow-f43e4ce"\nexec 8>own.lock\nflock -n 8 || exit 0\n')
    (sb / "own.lock").write_text("")


@unittest.skipUnless(POSIX, "needs POSIX symlinks and flock")
class Launchers(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = Path(self.t.name)
        build(self.root)
        self.o = load_orchestrator()

    def test_production_current_launch_sh_layout_resolves(self):                                  # 1
        r = self.o.resolve_locks(str(self.root), ["fusion", "rehabilitation"])
        # Fusion and Rehabilitation share directories with the correction sandbox, so its lock is held too (SANDBOX_SHARED); keys are returned sorted
        self.assertEqual([x["key"] for x in r], ["correction-sandbox", "fusion", "rehabilitation"])
        fusion = next(x for x in r if x["key"] == "fusion")
        self.assertTrue(fusion["identity"]["launcher"].endswith(os.path.join("releases", "v1", "launch.sh")))

    def test_correction_sandbox_own_lock_resolves(self):                                          # 2
        r = self.o.resolve_locks(str(self.root), ["promotion-sandbox"])
        self.assertEqual(r[0]["key"], "correction-sandbox")
        self.assertTrue(r[0]["lock"].endswith("own.lock"))

    def test_a_legitimate_release_directory_symlink_is_accepted(self):                            # 3
        self.assertTrue((self.root / "fusion-lab" / "current").is_symlink())
        self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_missing_release_pointer_is_refused(self):                                          # 4
        (self.root / "fusion-lab" / "current").unlink()
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_broken_release_pointer_is_refused(self):                                           # 5
        (self.root / "fusion-lab" / "current").unlink()
        os.symlink("releases/absent", self.root / "fusion-lab" / "current")
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_pointer_resolving_outside_the_engine_releases_is_refused(self):                    # 6
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "launch.sh").write_text(GOOD.format(d="fusion-lab", fd=8))
        (self.root / "fusion-lab" / "current").unlink()
        os.symlink(elsewhere, self.root / "fusion-lab" / "current")
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_launcher_that_only_mentions_the_lock_is_refused(self):                             # 7
        (self.root / "fusion-lab" / "releases" / "v1" / "launch.sh").write_text('#!/bin/sh\n# exec 8>"$root/locks/launch.lock"\necho "locks/launch.lock"\n')
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_launcher_that_opens_the_lock_but_never_flocks_it_is_refused(self):                 # 7
        (self.root / "fusion-lab" / "releases" / "v1" / "launch.sh").write_text('#!/bin/sh\nexec 8>"$root/locks/launch.lock"\n')
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_missing_authoritative_lock_is_refused_and_not_created(self):                       # 8
        lock = self.root / "fusion-lab" / "locks" / "launch.lock"
        lock.unlink()
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])
        self.assertFalse(lock.exists())

    def test_a_symbolic_linked_lock_is_refused(self):                                             # 9
        lock = self.root / "fusion-lab" / "locks" / "launch.lock"
        lock.unlink()
        (self.root / "real.lock").write_text("")
        os.symlink(self.root / "real.lock", lock)
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_hard_linked_lock_is_refused(self):                                                 # 10
        os.link(self.root / "fusion-lab" / "locks" / "launch.lock", self.root / "alias.lock")
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_a_running_writer_blocks_the_migration(self):                                         # 11
        import fcntl
        lock = str(self.root / "fusion-lab" / "locks" / "launch.lock")
        fd = os.open(lock, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(SystemExit):
                with self.o.exclusive([lock]):
                    pass
        finally:
            os.close(fd)

    def test_a_release_swap_after_resolution_is_detected(self):                                   # 12
        before = self.o.resolve_locks(str(self.root), ["fusion"])
        rel = self.root / "fusion-lab" / "releases" / "v2"
        rel.mkdir()
        (rel / "launch.sh").write_text(GOOD.format(d="fusion-lab", fd=8))
        (self.root / "fusion-lab" / "current").unlink()
        os.symlink("releases/v2", self.root / "fusion-lab" / "current")
        with self.assertRaises(SystemExit):
            self.o.assert_launchers_unchanged(str(self.root), ["fusion"], before)

    def test_a_changed_launcher_file_is_detected(self):                                           # 12
        before = self.o.resolve_locks(str(self.root), ["leverage"])
        (self.root / "leverage-lab" / "releases" / "v1" / "launch.sh").write_text(GOOD.format(d="leverage-lab", fd=8) + "# edited\n")
        with self.assertRaises(SystemExit):
            self.o.assert_launchers_unchanged(str(self.root), ["leverage"], before)

    def test_the_repository_launcher_cannot_substitute_for_a_missing_installed_one(self):         # 13
        self.assertTrue((REPO / "research" / "ubuntu" / "fusion-lab" / "launch.sh").is_file())
        shutil.rmtree(self.root / "fusion-lab" / "releases")
        with self.assertRaises(SystemExit):
            self.o.resolve_locks(str(self.root), ["fusion"])

    def test_an_independent_rehearsal_layout_is_supported(self):                                  # 14
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        build(Path(other.name), version="rehearsal-1")
        r = self.o.resolve_locks(other.name, ["fusion", "leverage"])
        engines = [x for x in r if x["key"] != "correction-sandbox"]       # the sandbox launcher is a fixed script, not a release directory
        self.assertEqual(sorted(x["key"] for x in engines), ["fusion", "leverage"])
        self.assertTrue(all(x["identity"]["launcher"].find("rehearsal-1") >= 0 for x in engines))

    def test_an_unfinished_deployment_journal_blocks_a_migration(self):                           # concurrent release swap
        j = self.root / "journal.jsonl"
        j.write_text('{"state":"PREPARED","release_id":"r"}\n{"state":"ACTIVATING","release_id":"r"}\n')
        ns = type("A", (), {"deployment_journal": str(j)})()
        with self.assertRaises(SystemExit):
            self.o.guard_deployment_journal(ns)
        j.write_text('{"state":"ACTIVE","release_id":"r"}\n')
        self.o.guard_deployment_journal(ns)


if __name__ == "__main__":
    unittest.main()
