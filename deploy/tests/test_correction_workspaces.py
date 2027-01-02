"""The two correction-sandbox generations are both preserved, and exactly one of them (V6, correction-shadow-f43e4ce) can ever run a scheduled tick, so learning evidence cannot be duplicated.
The V5 launcher (correction-shadow-efe62e8) is packaged unchanged; these tests read the packaged scripts and the coordinator's lock contract. No shell is executed."""
import re
import sys
import unittest
from pathlib import Path

from orchestrator_support import REPO, load_orchestrator

HOME = REPO / "deploy" / "ubuntu-v3" / "home"
V5 = (HOME / "correction-shadow-efe62e8" / "run").read_text()
V6 = (HOME / "correction-shadow-f43e4ce" / "run").read_text()


class Workspaces(unittest.TestCase):
    def test_a_v5_tick_is_redirected_to_v6_before_v5_takes_any_lock_or_state(self):
        i_redirect = V5.index('exec /bin/bash "$HOME/correction-shadow-f43e4ce/run" tick')
        self.assertLess(V5.index('if [[ "$1" == tick ]]'), i_redirect)
        self.assertLess(i_redirect, V5.index("flock"))                     # redirected before V5's own lock is touched
        self.assertLess(i_redirect, V5.index('cd "$HOME/correction-shadow-efe62e8"'))
        self.assertLess(i_redirect, V5.index("dispatch.py"))               # and before V5's dispatcher could run

    def test_each_generation_has_its_own_lock_and_writable_state(self):
        self.assertIn('cd "$HOME/correction-shadow-efe62e8"', V5)
        self.assertIn('cd "$HOME/correction-shadow-f43e4ce"', V6)
        for text in (V5, V6):
            self.assertIn("exec 8>own.lock", text)
            self.assertIn("flock -n 8", text)
            self.assertEqual(text.count("write-file"), 1)                                          # a single write rule ...
            self.assertIn('for dir in sandbox scratch; do args+=(--landlock-rule "path-beneath:write-file', text)
            self.assertIn(':$PWD/$dir"', text)                                                       # ... confined to the generation's own sandbox and scratch directories

    def test_v6_has_no_redirect_and_v5_is_never_the_migration_lock_owner(self):
        self.assertNotIn("efe62e8", V6)
        o = load_orchestrator()
        self.assertEqual(o.LOCK_CONTRACT["locks"]["correction-sandbox"]["path"].split("/")[0], "correction-shadow-f43e4ce")
        self.assertNotIn("efe62e8", repr(o.LOCK_CONTRACT))

    def test_the_install_map_preserves_both_launchers(self):
        m = (REPO / "deploy" / "ubuntu-v3" / "install-map.tsv").read_text()
        self.assertIn("correction-shadow-efe62e8/run", m)
        self.assertIn("correction-shadow-f43e4ce/run", m)


class ProductionIncrements(unittest.TestCase):
    def test_the_six_production_databases_make_exactly_twenty_increments(self):
        o = load_orchestrator()
        baseline = {"fusion": 3, "decision-evaluation": 2, "rehabilitation": 1, "promotion": 1, "promotion-sandbox": 6, "leverage": 1}
        got = {k: o.REGISTRY[k]["target"] - v for k, v in baseline.items()}
        self.assertEqual(got, {"fusion": 5, "decision-evaluation": 2, "rehabilitation": 3, "promotion": 7, "promotion-sandbox": 2, "leverage": 1})
        self.assertEqual((len(got), sum(got.values())), (6, 20))


if __name__ == "__main__":
    unittest.main()
