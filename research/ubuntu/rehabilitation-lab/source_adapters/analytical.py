"""Read-only adapter for the analytical market-structure streams (structure, levels, volume_reference, transition).

Reads analytical-evaluation/state/audit.db (replay-verified forecasts, frozen first version, outcomes, matched P&L) and the
evaluator's published report.json. Candidate generation for these streams is limited to post-hoc probability
interventions because the stored records contain probabilities and discrete context, not a numeric feature vector."""
import json

from configuration import ASSETS, BASE
from database import read_only
from source_adapters.base import Opp, Stream, SourceError

FAMILIES = ("structure", "levels", "volume_reference", "transition")
REGISTRY = {"structure": "struct-market-structure", "levels": "struct-levels",
            "volume_reference": "struct-volume-reference", "transition": "struct-transition"}
PRIMARY = "detailed"


def stream_id(family, asset):
    return f"analytical-{family.replace('_', '-')}-{asset.lower()}"


class AnalyticalSource:
    name = "analytical"

    def __init__(self, paths):
        self.paths = paths

    def check(self):
        return [] if self.paths.analytical_db.exists() else ["analytical-evaluation audit.db not found"]

    def read(self, check_refit=False):
        if not self.paths.analytical_db.exists():
            raise SourceError("analytical-evaluation audit.db not found")
        streams, meta = [], {"source": "analytical", "problems": [], "rows": 0, "latest_source_ms": None, "incidents": []}
        with read_only(self.paths.analytical_db) as db:
            tables = {r[0] for r in db.execute("select name from sqlite_master where type='table'")}
            if not {"forecasts", "versions"} <= tables:
                raise SourceError("analytical audit schema changed: forecasts/versions tables missing")
            cols = {r[1] for r in db.execute("pragma table_info(forecasts)")}
            need = {"id", "i", "v", "issued", "live", "y", "context"}
            if not need <= cols:
                raise SourceError("analytical forecasts schema changed: missing " + ",".join(sorted(need - cols)))
            rows = db.execute("select id,i,v,issued,live,y,pay,context from forecasts order by id,i").fetchall()
            vers = {}
            for r in db.execute("select id,v,selected,flags from versions order by id,v"):
                vers.setdefault(r["id"], []).append(dict(r))
            meta["incidents"] = [f"{r['id']}: {r['msg']}" for r in db.execute("select id,msg from incidents")] if "incidents" in tables else []
            run = db.execute("select max(at) from runs").fetchone() if "runs" in tables else None
            meta["latest_source_ms"] = run[0] if run and run[0] else None
        meta["rows"] = len(rows)
        existing = self._existing()
        grouped = {}
        for r in rows:
            live = json.loads(r["live"])
            if PRIMARY not in live or "frequency" not in live:
                continue
            ctx = json.loads(r["context"]) if r["context"] else {}
            regime = {k: ctx[k] for k in ("state", "trend") if ctx.get(k) is not None}
            grouped.setdefault(r["id"], []).append(Opp(
                slot=r["i"], issued_ms=r["issued"], version=r["v"], p=float(live[PRIMARY]), base=float(live["frequency"]),
                y=r["y"], pay=json.loads(r["pay"]) if r["pay"] else None, regime=regime))
        for fam in FAMILIES:
            for asset in ASSETS:
                sid = f"{fam}_{asset}"
                v = vers.get(sid)
                if not v:
                    continue
                latest = v[-1]
                try:
                    flags = json.loads(latest["flags"]) if latest["flags"] else []
                except ValueError:
                    flags = []
                decision = dict(version=latest["v"], selected=latest["selected"], flags=flags,
                                rejected=bool(flags) and latest["selected"] == BASE)
                streams.append(Stream(
                    model_id=stream_id(fam, asset), family=f"analytical_{fam}", asset=asset, source="analytical",
                    label=f"{asset} {fam.replace('_', ' ')} model", key=sid, version=latest["v"],
                    opps=sorted(grouped.get(sid, []), key=lambda o: o.slot), registry_id=f"{REGISTRY[fam]}-{asset.lower()}",
                    decision=decision, existing_verdict=existing.get(sid), latest_source_ms=meta["latest_source_ms"],
                    refit_supported=False))
        return streams, meta

    def _existing(self):
        out = {}
        try:
            report = json.loads(self.paths.analytical_report.read_text())
        except (OSError, ValueError):
            return out
        for it in report.get("items", []):
            last = it.get("last") or {}
            out[it.get("id")] = dict(verdict=last.get("verdict"), review_start=last.get("start"),
                                     progress=(it.get("progress") or {}).get("verdict"))
        return out
