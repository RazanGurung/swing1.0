"""Risk findings: factual observations about what Central's own leverage trials showed, each tied to the decisions and trial it came from.

A finding is an OBSERVATION. It is never treated as learned until a later policy that acts on it is shown, on new independent opportunities, to do better
(that is what policy reviews are for). Hindsight-only findings are labelled as such and must not be read as something that could have been known beforehand."""
import json

import configuration as C


def _flip(vec):
    """Lowest leverage above 1x whose result is negative while 1x was positive, or None."""
    if vec.get(1, 0) <= 0:
        return None
    for l in sorted(vec):
        if l > 1 and vec[l] < 0:
            return l
    return None


def record(db, now):
    rows = db.execute("SELECT x.asset,x.start_ms,x.vector,o.provenance,o.central_leverage,h.best_leverage,h.best_pnl_usd FROM opportunity_outcomes x "
                      "JOIN opportunities o ON o.asset=x.asset AND o.start_ms=x.start_ms LEFT JOIN hindsight h ON h.asset=x.asset AND h.start_ms=x.start_ms").fetchall()
    n = 0
    for r in rows:
        vec = {int(k): v for k, v in json.loads(r["vector"]).items()}
        hist, pros = (1, 0) if r["provenance"] == "HISTORICAL_RECONSTRUCTION" else (0, 1)
        refs = C.dump(dict(asset=r["asset"], start_ms=r["start_ms"], source="central trials"))
        f = _flip(vec)
        if f:
            cur = db.execute("INSERT OR IGNORE INTO risk_findings VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                             (f"F-flip-{r['asset']}-{r['start_ms']}", "HIGHER_LEVERAGE_REVERSED_PROFIT", r["asset"],
                              f"1x earned {vec[1]:+.2f} USD but {f}x lost {vec[f]:+.2f} USD on the same opportunity (the extra leverage turned a gain into a loss; Central's own trial)",
                              None, refs, 1, hist, pros, "OBSERVED", now))
            n += cur.rowcount
        if r["best_leverage"] is not None and r["best_leverage"] != r["central_leverage"]:
            cur = db.execute("INSERT OR IGNORE INTO risk_findings VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                             (f"F-hindsight-{r['asset']}-{r['start_ms']}", "HINDSIGHT_BEST_LEVERAGE_DIFFERED", r["asset"],
                              f"With hindsight {r['best_leverage']}x was best ({r['best_pnl_usd']:+.2f} USD) while Central used {r['central_leverage']}x. This could not have been known at entry.",
                              None, refs, 1, hist, pros, "HINDSIGHT_ONLY", now))
            n += cur.rowcount
    return n
