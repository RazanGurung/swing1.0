"""Seeded synthetic decision populations in Fusion's real schema, for the Central Brain's learning tests. Nothing here is told to the learner: the generator holds a hidden structure
(which specialists are informative, which decision-time conditions change returns) and the tests check whether the autonomous machinery discovers it, or correctly reports nothing
when the population has no structure."""
import json
import random
from pathlib import Path

import common  # noqa: F401
import database as D
from configuration import dump

B = 4 * 3600 * 1000
T0 = 1_700_000_000_000 // B * B
MEMBERS = ("price", "activity", "combined", "structure", "levels", "volume_reference")
INFORMATIVE = {"price": 0.30, "activity": 0.22, "combined": 0.30, "structure": 0.0, "levels": 0.0, "volume_reference": 0.0}   # signal strength per specialist (0 = noise)
REGIMES = ("bullish_normal", "bearish_normal", "bullish_high", "bearish_high")


def open_world(path):
    db = D.migrate(D.open_db(Path(path)), T0)
    for pid, kind in (("primary@1", "PRIMARY"), ("frozen_baseline@1", "FROZEN")):
        db.execute("INSERT OR IGNORE INTO fusion_policies VALUES(?,?,?,?,?,?)", (pid, "{}", "h-" + pid, None, T0, None))
    db.execute("INSERT OR IGNORE INTO fusion_portfolios VALUES('fusion-primary','PRIMARY','primary@1',?,10000,NULL)", (T0,))
    db.execute("INSERT OR IGNORE INTO fusion_portfolios VALUES('fusion-frozen-baseline','FROZEN','frozen_baseline@1',?,10000,NULL)", (T0,))
    return db


def stages(conflict, unc):
    return dump([dict(stage="DISAGREEMENT_AND_UNCERTAINTY", status="OK", data=dict(family_conflict=bool(conflict))),
                 dict(stage="EXPECTED_VALUE", status="OK", data=dict(ev_unit=0.01))])


class Effects:
    """Hidden structure. `caution` and `strength` are conjunctions of decision-time feature values and the shift they cause in return on margin."""
    def __init__(self, caution=None, strength=None, caution_shift=-0.12, strength_shift=0.10, nested=None, nested_shift=0.0):
        self.caution, self.strength = caution, strength
        self.caution_shift, self.strength_shift = caution_shift, strength_shift
        self.nested, self.nested_shift = nested, nested_shift


def hits(cond, f):
    return cond is not None and all(f.get(k) == v for k, v in cond.items())


def populate(db, *, slots, seed, effects=None, start_slot=0, flags=None, frozen_duplicates=False, base_edge=0.08, noise=0.05, evidence="PROSPECTIVE_SHADOW_EXECUTION", only_assets=("BTC", "ETH")):
    """Insert `slots` four-hour slots for each asset with a decision, a position and a settled result in the primary portfolio (and, optionally, the same opportunities in the frozen
    portfolio). Returns the list of decision ids."""
    rnd = random.Random(seed)
    effects = effects or Effects()
    ids = []
    with D.tx(db):
        for s in range(start_slot, start_slot + slots):
            for asset in only_assets:
                u = 1 if rnd.random() < 0.5 else 0                                   # the realised direction
                regime = rnd.choice(REGIMES)
                lev = rnd.choice((2, 3, 5, 8, 10, 15))
                ps = {}
                for m in MEMBERS:
                    sig = INFORMATIVE[m]
                    ps[m] = min(0.95, max(0.05, 0.5 + sig * (1 if u else -1) * rnd.uniform(0.2, 1.0) + rnd.gauss(0, 0.12)))
                ml = [ps["price"], ps["activity"], ps["combined"]]
                st = [ps["structure"], ps["levels"], ps["volume_reference"]]
                conflict = (sum(ml) / 3 > 0.5) != (sum(st) / 3 > 0.5)
                w = {m: 1 / 6 for m in MEMBERS}
                p_f = sum(w[m] * ps[m] for m in MEMBERS)
                side = 1 if p_f > 0.5 else -1
                unc = abs(rnd.gauss(0.3, 0.1))
                feats = dict(asset=asset, regime=regime, side=side, leverage_band="1-3" if lev <= 3 else "4-8" if lev <= 8 else "9-14" if lev <= 14 else "15-20",
                             families="DISAGREE" if conflict else "AGREE", uncertainty="LOW" if unc < 0.2 else "MID" if unc < 0.5 else "HIGH")
                correct = (side == 1) == (u == 1)
                y = (base_edge if correct else -base_edge) + rnd.gauss(0, noise)
                if hits(effects.caution, feats):
                    y += effects.caution_shift
                if hits(effects.strength, feats):
                    y += effects.strength_shift
                if effects.nested and hits(effects.nested, feats):
                    y += effects.nested_shift
                target = T0 + (s + 1) * B
                for pid, pol in (("fusion-primary", "primary@1"),) + ((("fusion-frozen-baseline", "frozen_baseline@1"),) if frozen_duplicates else ()):
                    did = f"D-{seed}-{pid[7:10]}-{asset}-{s}"
                    margin = 100.0
                    db.execute("INSERT INTO fusion_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (did, pid, pol, asset, s, target, target - B + 900_000, target - B + 900_000, "PROSPECTIVE_SHADOW", "TRADE", side, lev, margin, 5.0, p_f, unc, 1.0, 1.0, regime, None, None, None, None, None,
                                stages(conflict, unc), "{}"))
                    for m in MEMBERS:
                        db.execute("INSERT INTO fusion_decision_inputs VALUES(?,?,?,?,?,?,?,?)", (did, m, ps[m], 1, "ELIGIBLE", "NORMAL", w[m], None))
                    pos = "P-" + did
                    db.execute("INSERT INTO fusion_positions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pos, did, pid, asset, side, lev, margin, 5.0, target, 4 * B, "{}", "{}", "{}", "{}", target))
                    net = y * margin
                    entry = 100.0
                    exit_ = entry * (1.01 if u else 0.99)
                    db.execute("INSERT INTO fusion_position_results VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                               (pos, "SETTLED", net, net + 0.4, 0.2, 0.1, 0.1, entry, exit_, target, target + 4 * B, "HORIZON", max(net, 0) + 0.5, -abs(net) * 0.5, 0, evidence,
                                dump(flags(feats) if callable(flags) else (flags or [])), target + 4 * B, "{}"))
                    db.execute("INSERT INTO fusion_attributions VALUES(?,?,?)", (pos, target + 4 * B, dump(dict(prediction=dict(actual_up=u, side=side), entry=dict(entry_cost_bps=1.0)))))
                    ids.append(did)
    return ids


def reflect_all(db, now, limit=100000, portfolio="fusion-primary", base_margin_usd=100.0):
    import brain_reflection as BR
    with D.tx(db):
        return BR.run(db, portfolio, now, limit=limit, base_margin_usd=base_margin_usd)


def end_ms(slots, start=0):
    return T0 + (start + slots + 1) * B + 4 * B + 1


REASONS = ("EDGE_BELOW_THRESHOLD", "NEGATIVE_EV", "RISK_CAP", "UNCERTAINTY_HIGH")


class Abstain:
    """Hidden structure of the rejected-opportunity population: conjunctions that shift the 1x return a rejected opportunity would have earned."""
    def __init__(self, missed=None, missed_shift=0.10, justified=None, justified_shift=-0.07):
        self.missed, self.missed_shift, self.justified, self.justified_shift = missed, missed_shift, justified, justified_shift


def populate_rejections(db, *, slots, seed, structure=None, start_slot=0, flags=None, assets=("BTC", "ETH"), evidence="POSITION_SPECIFIC_SIMULATION", noise=0.05, absolute=False, skip_alt=None, y_override=None, member_fn=None, ev_effect=0.0):
    """Rejected opportunities only (no executed trade at all) with counterfactuals. Returns decision ids. `absolute=True` gives each decision the real slot number and the target candle that slot
    implies ((slot+2) x 4h), so Central's ledger can be matched to it; `skip_alt(k)` leaves decision number k without any alternative assessment."""
    rnd = random.Random(seed)
    structure = structure or Abstain()
    ids = []
    with D.tx(db):
        for s in range(start_slot, start_slot + slots):
            for asset in assets:
                reason = rnd.choice(REASONS)
                regime = rnd.choice(REGIMES)
                unc = abs(rnd.gauss(0.3, 0.1))
                p_f = 0.5 + rnd.uniform(-0.12, 0.12)
                ev = (0.02 if reason == "EDGE_BELOW_THRESHOLD" else -0.01 if reason == "NEGATIVE_EV" else rnd.choice((0.02, -0.02)))
                conflict = rnd.random() < 0.5
                feats = dict(asset=asset, regime=regime, side=1 if p_f > 0.5 else -1, leverage_band=None, families="DISAGREE" if conflict else "AGREE",
                             uncertainty="LOW" if unc < 0.2 else "MID" if unc < 0.5 else "HIGH", reason=reason)
                y = rnd.gauss(0.0, noise)
                if ev_effect and ev > 0:
                    y += ev_effect
                if structure.missed and hits(structure.missed, feats):
                    y += structure.missed_shift
                if structure.justified and hits(structure.justified, feats):
                    y += structure.justified_shift
                k = len(ids)
                slot_no = T0 // B + s if absolute else s
                if y_override is not None:
                    y = y_override(k, asset, s, y, rnd)
                t = (slot_no + 2) * B if absolute else T0 + (s + 1) * B
                did = f"R-{seed}-{asset}-{s}"
                stg = dump([dict(stage="DISAGREEMENT_AND_UNCERTAINTY", status="OK", data=dict(family_conflict=conflict)), dict(stage="EXPECTED_VALUE", status="OK", data=dict(ev_unit=ev))])
                db.execute("INSERT INTO fusion_decisions VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           (did, "fusion-primary", "primary@1", asset, slot_no, t, t - B + 900_000, t - B + 900_000, "PROSPECTIVE_SHADOW", "NO_TRADE", None, 0, None, None, p_f, unc, ev, 0.0, regime, None, None, None, None, reason, stg, "{}"))
                mp = member_fn(rnd, k, p_f) if member_fn else {m: min(0.95, max(0.05, p_f + rnd.gauss(0, 0.05))) for m in MEMBERS}
                for m in MEMBERS:
                    db.execute("INSERT INTO fusion_decision_inputs VALUES(?,?,?,?,?,?,?,?)", (did, m, mp[m], 1, "ELIGIBLE", "NORMAL", 1 / 6, None))
                fl = flags(feats) if callable(flags) else (flags or [])
                if not (skip_alt and skip_alt(k)):
                    db.execute("INSERT INTO fusion_counterfactuals VALUES(?,?,?,?,?,?,?)", (did, "NO_TRADE_ALT", 1, y * 100.0, evidence, t + 4 * B, dump(dict(status="SETTLED", flags=fl))))
                ids.append(did)
    return ids


def central_ledger(db_rows=()):
    """An in-memory stand-in for Central's ledger with its real `decisions` shape. Rows are (asset, slot, y, scored_ms[, at_ms]); `at` defaults to the inside of the slot's decision interval."""
    import sqlite3
    c = sqlite3.connect(":memory:")
    c.execute("create table decisions(c,i,at,body,y,scored,primary key(c,i))")
    for r in db_rows:
        add_central(c, *r)
    return c


def add_central(c, asset, slot, y, scored, at=None):
    c.execute("insert or replace into decisions values(?,?,?,?,?,?)", (asset, slot, B * (slot + 1) + 900_000 if at is None else at, "{}", y, scored))
    c.commit()
