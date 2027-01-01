"""Locates and imports the canonical, shared financial simulation library (`execution-lab/simulation`, `execution-lab/exits`) and Central's pinned mechanics.

Fusion contains NO financial simulator of its own. Margin, fees, slippage, funding and liquidation are Central's (hash-pinned, loaded unmodified); position-specific settlement is
`simulation.simulate`; capital accounting is `simulation.portfolio.Account`; exit rules are `exits.policies`. If any of them is missing or its pin differs, Fusion reports
simulation as unavailable and opens no new position; it never falls back to a private implementation."""
import json
import os
import sys
from pathlib import Path


class SimulationUnavailable(Exception):
    pass


def locate(home):
    cands = []
    if os.environ.get("FUSION_EXECUTION_LAB"):
        cands.append(Path(os.environ["FUSION_EXECUTION_LAB"]))
    cands += [Path(home) / "execution-lab" / "current", Path(home) / "execution-lab", Path(__file__).resolve().parent.parent / "execution-lab"]
    for c in cands:
        if (c / "simulation" / "settlement.py").is_file() and (c / "exits" / "policies.py").is_file():
            return c
    raise SimulationUnavailable("the execution engine's simulation library was not found; no position can be opened or settled")


class Sim:
    def __init__(self, home, central_dir):
        self.root = locate(home)
        if str(self.root) not in sys.path:
            sys.path.append(str(self.root))          # appended, so Fusion's own modules always win a name clash
        import simulation
        from exits import policies as exit_policies
        from simulation import mechanics, portfolio, settlement
        from simulation import market as market_mod
        from simulation import position as position_mod
        self.simulation, self.exit_policies = simulation, exit_policies
        self.mechanics, self.portfolio, self.settlement, self.market_mod, self.position_mod = mechanics, portfolio, settlement, market_mod, position_mod
        try:
            self.mech = mechanics.load(central_dir)
        except mechanics.MechanicsUnavailable as e:
            raise SimulationUnavailable(str(e))
        self.exec_proto = json.loads((self.root / "protocols" / "protocol_v1.json").read_text())
        if self.exec_proto["hard_limits"]["max_leverage"] != 20:
            raise SimulationUnavailable("the execution protocol changed the leverage ceiling")

    def rule(self, cfg):
        return self.exit_policies.make(cfg, self.exec_proto)

    def feeds(self, feed_db, books_db):
        return self.mechanics.feeds(feed_db, books_db)

    def market(self, feed, books):
        return self.market_mod.MarketData(feed, books, self.mech)

    def spec(self, **kw):
        return self.position_mod.PositionSpec(**kw)
