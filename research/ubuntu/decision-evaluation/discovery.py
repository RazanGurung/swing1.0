"""Generic weakness discovery: bounded, template-free search over the dimensions the engine already records, with a family-wise false-discovery control.

What it does
  * Builds one analytical view of the existing review/evaluation rows (nothing is copied elsewhere); every derived dimension carries only information available AT decision time. Numeric
    dimensions are binned with boundaries computed from EARLIER decisions only, and a row with too little history is left out of that dimension (never filled with a default).
  * Searches every single dimension level and every pair of dimension levels (depth 2, a hard bound) for a group whose outcome differs from the rest. A pair must differ from each of its parent
    groups' remaining rows too, so a pair that merely restates a single dimension is not reported as an interaction.
  * Controls the family-wise error with a max-statistic permutation null (outcomes are shuffled within time blocks, which preserves period-to-period differences and removes any association with the
    dimensions). A group is a candidate only when it beats the null maximum, has a material effect, a minimum number of independent opportunities, and the same sign in both halves of time.
  * Runs a second scan with the same machinery on PARTICIPATION (did the system act at all?), which is how a behaviour it never shows is found: no template names it.

What it does not do
  * It never claims a cause. A candidate is an ASSOCIATION to investigate, with the competing explanations listed beside it. A statistically unusual group is not proof of a failure and nothing
    here proposes a change; a research question is created and the experiment that could separate the explanations is requested from the components that own them.
  * It never reads an outcome that was not matured, never sees the sealed holdout, and an empty result is a valid, recorded result (the number of groups tested and the null threshold are stored)."""
import hashlib
import json
import math
import random

VERSION = "de-discovery-v1"
POLICY = dict(version=VERSION, min_group=12, min_rest=12, min_history_for_bins=30, bins=3, max_depth=2, permutations=200, fwer=0.05, min_effect_return=0.02, min_effect_rate=0.10,
              min_half=5, block_ms=7 * 24 * 3600 * 1000, max_cells=4000, max_candidates=12)

COMPETING = ("forecast calibration deteriorated in this group", "correlated model errors", "regime dependence", "an incorrect expected-payoff assumption", "excessive leverage",
             "execution cost underestimated", "concentration in a single market event", "normal statistical variation (a group chosen after looking at many)")


# ---- dimensions (decision-time information only) ------------------------------------------------------------------------------------------------------------------------
def _fdir(r):
    p = r.get("p_fused")
    return None if p is None else "LONG_FORECAST" if p > 0.5 else "SHORT_FORECAST" if p < 0.5 else "NEUTRAL_FORECAST"


def _lev(r):
    if r["action"] != "TRADE":
        return None
    l = r["leverage"]
    return "1x" if l <= 1 else "2-3x" if l <= 3 else "4-9x" if l <= 9 else "10x+"


def _hour(r):
    h = (r["target_ms"] // 3_600_000) % 24
    return "00-07" if h < 8 else "08-15" if h < 16 else "16-23"


def _dow(r):
    d = (r["target_ms"] // 86_400_000 + 4) % 7                 # 1970-01-01 was a Thursday
    return "WEEKEND" if d in (5, 6) else "WEEKDAY"


CATEGORICAL = (("asset", lambda r: r["asset"]), ("engine", lambda r: r["source_engine"]), ("forecast_direction", _fdir), ("regime", lambda r: r.get("regime") or "UNKNOWN"),
               ("leverage_bucket", _lev), ("policy", lambda r: r.get("policy_id")), ("utc_block", _hour), ("day_type", _dow), ("first_stop", lambda r: r.get("first_stop")))
NUMERIC = (("confidence", lambda r: None if r.get("p_fused") is None else abs(r["p_fused"] - 0.5)), ("uncertainty", lambda r: r.get("uncertainty")), ("forecast_change", lambda r: r.get("_dp")))
RESULT_DESCRIPTORS = ("leverage_bucket", "first_stop")
DIMENSIONS = tuple(n for n, _ in CATEGORICAL) + tuple(n for n, _ in NUMERIC)


def annotate(rows, policy=POLICY):
    """rows -> rows with `_dims` ({dimension: level}) and `_block`. Chronological; every numeric bin edge comes from rows decided EARLIER (strictly earlier target)."""
    rows = sorted(rows, key=lambda r: (r["target_ms"], r["asset"], r["source_engine"], r.get("portfolio_id") or "", r["review_id"]))
    last_p = {}
    for r in rows:                                                   # the forecast change versus the previous decision on the same asset and engine (earlier decisions only)
        k = (r["source_engine"], r["asset"])
        r["_dp"] = None if r.get("p_fused") is None or k not in last_p else r["p_fused"] - last_p[k]
        if r.get("p_fused") is not None:
            last_p[k] = r["p_fused"]
    history = {n: [] for n, _ in NUMERIC}
    pending = {n: [] for n, _ in NUMERIC}
    t_prev = None
    for r in rows:
        if t_prev is not None and r["target_ms"] != t_prev:
            for n in history:                                       # rows of the SAME target time are not 'earlier'
                history[n].extend(pending[n])
                pending[n] = []
        t_prev = r["target_ms"]
        dims = {}
        for n, f in CATEGORICAL:
            v = f(r)
            if v is not None:
                dims[n] = str(v)
        for n, f in NUMERIC:
            v = f(r)
            if v is None:
                continue
            h = history[n]
            if len(h) >= policy["min_history_for_bins"]:
                s = sorted(h)
                cuts = [s[(len(s) * k) // policy["bins"]] for k in range(1, policy["bins"])]
                dims[n] = "Q%d" % (1 + sum(1 for c in cuts if v >= c))
            pending[n].append(v)
        r["_dims"] = dims
        r["_block"] = r["target_ms"] // policy["block_ms"]
    return rows


# ---- the scan -------------------------------------------------------------------------------------------------------------------------------------------------------------------
def _welch(n1, s1, q1, n2, s2, q2):
    if n1 < 2 or n2 < 2:
        return 0.0
    m1, m2 = s1 / n1, s2 / n2
    v1, v2 = max(q1 / n1 - m1 * m1, 0.0) * n1 / (n1 - 1), max(q2 / n2 - m2 * m2, 0.0) * n2 / (n2 - 1)
    se = math.sqrt(v1 / n1 + v2 / n2)
    return 0.0 if se < 1e-12 else (m1 - m2) / se


def _cells(rows, policy):
    """{cell: [row indices]} for every single level and every pair of levels (depth 2), with the group-size floor applied."""
    by_dim = {}
    for i, r in enumerate(rows):
        for d, v in r["_dims"].items():
            by_dim.setdefault((d, v), []).append(i)
    single = {k: ix for k, ix in by_dim.items() if len(ix) >= policy["min_group"]}
    cells = {(k,): ix for k, ix in single.items()}
    keys = sorted(single)
    for a in range(len(keys)):
        for b in range(a + 1, len(keys)):
            if keys[a][0] == keys[b][0]:
                continue
            sb = set(single[keys[b]])
            both = [i for i in single[keys[a]] if i in sb]
            if len(both) >= policy["min_group"]:
                cells[(keys[a], keys[b])] = both
    return cells, single


def _stat(cell, ix, y, tot, parents, single, policy):
    """The cell's standardized difference from the rows it is compared with. A single level is compared with everything else; a pair with the rest of EACH parent level (the smaller of the two
    |z| is kept), so an interaction has to add something beyond either of its parents."""
    n, s, q = len(ix), 0.0, 0.0
    for i in ix:
        s += y[i]
        q += y[i] * y[i]
    if len(cell) == 1:
        nr = tot[0] - n
        return _welch(n, s, q, nr, tot[1] - s, tot[2] - q) if nr >= policy["min_rest"] else 0.0
    zs = []
    for p in parents:
        pn, ps, pq = p
        if pn - n < policy["min_rest"]:
            return 0.0
        zs.append(_welch(n, s, q, pn - n, ps - s, pq - q))
    if not zs or any(z == 0 for z in zs) or len({1 if z > 0 else -1 for z in zs}) > 1:
        return 0.0
    return min(zs, key=abs)


def _sums(ix, y):
    s = q = 0.0
    for i in ix:
        s += y[i]
        q += y[i] * y[i]
    return (len(ix), s, q)


def _all_z(cells, single, y, policy):
    tot = (len(y), sum(y), sum(v * v for v in y))
    psum = {k: _sums(ix, y) for k, ix in single.items()}
    out = {}
    for cell, ix in cells.items():
        parents = [psum[k] for k in cell] if len(cell) == 2 else None
        out[cell] = _stat(cell, ix, y, tot, parents, single, policy)
    return out


def scan(rows, outcome, policy=POLICY, seed_text="", effect_key="min_effect_return", skip=None):
    """rows: annotated rows. outcome(row) -> float or None. Returns the full, honest result including a run with nothing found."""
    rows = [r for r in rows if outcome(r) is not None]
    y = [float(outcome(r)) for r in rows]
    digest = hashlib.sha256(json.dumps([[r["review_id"], round(v, 9)] for r, v in zip(rows, y)], separators=(",", ":")).encode()).hexdigest()[:16]
    res = dict(version=VERSION, population_digest=digest, n=len(rows), tested_cells=0, null_threshold=None, permutations=0, candidates=[], status="INSUFFICIENT_EVIDENCE")
    if skip is not None and skip(digest):
        res["status"] = "UNCHANGED"                                  # the same population was already searched: nothing to redo
        return res
    if len(rows) < 2 * policy["min_group"]:
        res["reason"] = f"{len(rows)} opportunities are fewer than twice the minimum group size"
        return res
    cells, single = _cells(rows, policy)
    if len(cells) > policy["max_cells"]:
        keep = sorted(cells, key=lambda c: (-len(cells[c]), str(c)))[:policy["max_cells"]]
        cells = {c: cells[c] for c in keep}
        res["truncated"] = True
    res["tested_cells"] = len(cells)
    if not cells:
        res["status"] = "NO_GROUPS_LARGE_ENOUGH"
        return res
    z_obs = _all_z(cells, single, y, policy)
    blocks = {}
    for i, r in enumerate(rows):
        blocks.setdefault(r["_block"], []).append(i)
    rnd = random.Random(int(hashlib.sha256((digest + seed_text).encode()).hexdigest()[:12], 16))
    maxes = []
    for _ in range(policy["permutations"]):
        yp = list(y)
        for ix in blocks.values():
            vals = [y[i] for i in ix]
            rnd.shuffle(vals)
            for i, v in zip(ix, vals):
                yp[i] = v
        maxes.append(max((abs(z) for z in _all_z(cells, single, yp, policy).values()), default=0.0))
    maxes.sort()
    thr = maxes[min(len(maxes) - 1, int(math.ceil((1 - policy["fwer"]) * len(maxes))) - 1)]
    res.update(null_threshold=round(thr, 4), permutations=len(maxes))
    eff_min = policy[effect_key]
    half = sorted({r["target_ms"] for r in rows})[len({r["target_ms"] for r in rows}) // 2]
    out = []
    for cell, ix in cells.items():
        z = z_obs[cell]
        if abs(z) <= thr:
            continue
        inside = [y[i] for i in ix]
        member = set(ix)
        rest = [y[i] for i in range(len(y)) if i not in member]
        eff = sum(inside) / len(inside) - sum(rest) / len(rest)
        if abs(eff) < eff_min:
            continue
        e1 = [y[i] for i in ix if rows[i]["target_ms"] < half]
        e2 = [y[i] for i in ix if rows[i]["target_ms"] >= half]
        r1 = [y[i] for i in range(len(y)) if i not in member and rows[i]["target_ms"] < half]
        r2 = [y[i] for i in range(len(y)) if i not in member and rows[i]["target_ms"] >= half]
        if min(len(e1), len(e2)) < policy["min_half"] or not r1 or not r2:
            continue
        d1, d2 = sum(e1) / len(e1) - sum(r1) / len(r1), sum(e2) / len(e2) - sum(r2) / len(r2)
        if d1 * eff <= 0 or d2 * eff <= 0:
            continue                                               # the difference did not hold in both halves of time
        p = (1 + sum(1 for m in maxes if m >= abs(z))) / (len(maxes) + 1)
        out.append(dict(cell=[list(c) for c in cell], dims=sorted({c[0] for c in cell}), depth=len(cell), n=len(ix), n_rest=len(rest), mean_in=round(sum(inside) / len(inside), 6),
                        mean_rest=round(sum(rest) / len(rest), 6), effect=round(eff, 6), z=round(z, 4), fwer_p=round(p, 4), halves=[round(d1, 6), round(d2, 6)],
                        evidence_class="ASSOCIATION", reviews=sorted(rows[i]["review_id"] for i in ix)[:20]))
    out.sort(key=lambda c: (-abs(c["z"]), json.dumps(c["cell"])))
    res["candidates"] = _prune(out)[:policy["max_candidates"]]
    res["status"] = "CANDIDATES_FOUND" if res["candidates"] else "NOTHING_RELIABLE_FOUND"
    return res


def _prune(cands):
    """A pair that does not move the effect beyond a reported single parent is a restatement of it; the single level is kept."""
    mirrored = set()                  # the two levels of a binary dimension describe the same split from opposite sides: report the smaller group once
    for a in cands:
        for b in cands:
            if a is not b and a["depth"] == b["depth"] == 1 and a["dims"] == b["dims"] and a["n"] == b["n_rest"] and a["n_rest"] == b["n"] and a["effect"] * b["effect"] < 0:
                mirrored.add(json.dumps(b["cell"]) if (b["n"], b["mean_in"]) > (a["n"], a["mean_in"]) else json.dumps(a["cell"]))
    cands = [c for c in cands if json.dumps(c["cell"]) not in mirrored]
    singles = {json.dumps(c["cell"]): c for c in cands if c["depth"] == 1}
    out = []
    for c in cands:
        if c["depth"] == 2 and any(json.dumps([p]) in singles and abs(c["effect"]) < abs(singles[json.dumps([p])]["effect"]) * 1.25 for p in c["cell"]):
            continue
        out.append(c)
    return out


# ---- the two scans over the engine's own rows ------------------------------------------------------------------------------------------------------------------------------
def outcome_trade(r):
    return None if r["action"] != "TRADE" or r.get("realized_net_usd") is None or not r.get("margin_usd") else r["realized_net_usd"] / r["margin_usd"]


def outcome_abstention(r):
    m = r.get("alt_margin_usd")
    return None if r["action"] != "NO_TRADE" or r.get("alt_net_usd") is None or not m else r["alt_net_usd"] / m


def outcome_participation(r):
    return 1.0 if r["action"] == "TRADE" else 0.0


def independent(rows, preferred=("fusion-primary", "central-primary")):
    """One row per (engine, asset, slot): the primary portfolio's if present."""
    best = {}
    for r in rows:
        k = (r["source_engine"], r["asset"], r["slot"])
        rank = preferred.index(r["portfolio_id"]) if r["portfolio_id"] in preferred else len(preferred)
        if k not in best or rank < best[k][0]:
            best[k] = (rank, r)
    return [v[1] for v in best.values()]


def load_rows(eng):
    return [dict(r) for r in eng.db.execute("""
        SELECT r.review_id,r.source_engine,r.portfolio_id,r.policy_id,r.asset,r.slot,r.target_ms,r.action,r.side,r.leverage,r.margin_usd,r.regime,r.p_fused,r.uncertainty,
               e.financial_outcome,e.realized_net_usd,e.alt_net_usd,e.alt_margin_usd,e.evidence_provenance,
               (SELECT condition FROM abstention_conditions c WHERE c.review_id=r.review_id AND c.role='FIRST_STOP') AS first_stop
        FROM decision_reviews r JOIN decision_evaluations e ON e.review_id=r.review_id
        JOIN (SELECT review_id, max(rev) m FROM decision_evaluations GROUP BY review_id) x ON x.review_id=e.review_id AND x.m=e.rev
        WHERE e.financial_outcome != 'UNRESOLVED' ORDER BY r.target_ms, r.asset""")]


def run_all(rows, policy=POLICY, skip=None):
    rows = annotate(independent(rows), policy)
    trades = scan(rows, outcome_trade, policy, "TRADES", skip=(lambda d: skip("TRADES", d)) if skip else None)
    abst = scan(rows, outcome_abstention, policy, "ABSTENTIONS", skip=(lambda d: skip("ABSTENTIONS", d)) if skip else None)
    # participation must not be explained by descriptors OF the decision's result (the leverage of a taken trade, the condition that stopped an abstention): they would be tautologies
    part_rows = [dict(r, _dims={d: v for d, v in r["_dims"].items() if d not in RESULT_DESCRIPTORS}) for r in rows]
    part = scan(part_rows, outcome_participation, policy, "PARTICIPATION", effect_key="min_effect_rate", skip=(lambda d: skip("PARTICIPATION", d)) if skip else None)
    return dict(trades=trades, abstentions=abst, participation=part)


# ---- persistence (append-only) ----------------------------------------------------------------------------------------------------------------------------------------------
def _key(c):
    return "&".join(f"{d}={v}" for d, v in c["cell"])


def run(eng, now):
    """Search the engine's own evaluated decisions. A population that was already searched is not searched again. Stores the run even when nothing is found: how much was examined
    is part of the result."""
    import database as D
    from configuration import canonical, digest
    rows = load_rows(eng)
    known = {(r[0], r[1]) for r in eng.db.execute("SELECT scan,population_digest FROM discovery_runs")}
    out = run_all(rows, POLICY, skip=lambda scan_name, d: (scan_name, d) in known)
    summary = {}
    with D.tx(eng.db):
        for name, res in out.items():
            scan_name = name.upper()
            summary[name] = dict(status=res["status"], n=res["n"], tested=res["tested_cells"], found=len(res["candidates"]))
            if res["status"] == "UNCHANGED":
                continue
            cur = eng.db.execute("INSERT OR IGNORE INTO discovery_runs(at_ms,scan,population_digest,n,tested_cells,null_threshold,permutations,status,policy) VALUES(?,?,?,?,?,?,?,?,?)",
                                 (int(now), scan_name, res["population_digest"], res["n"], res["tested_cells"], res["null_threshold"], res["permutations"], res["status"], canonical(POLICY)))
            if cur.rowcount == 0:
                continue
            run_id = cur.lastrowid
            for c in res["candidates"]:
                did = "D-" + digest((scan_name, _key(c)), 16)
                eng.db.execute("INSERT OR IGNORE INTO discoveries VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (did, run_id, scan_name, _key(c), canonical(c["dims"]), c["n"], c["effect"], c["z"], c["fwer_p"], c["evidence_class"], int(now), canonical(c)))
                eng.db.execute("INSERT OR IGNORE INTO discovery_sightings(discovery_id,run_id,at_ms,n,effect,z) VALUES(?,?,?,?,?,?)", (did, run_id, int(now), c["n"], c["effect"], c["z"]))
    return summary
