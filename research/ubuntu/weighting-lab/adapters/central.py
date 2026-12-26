"""Read-only adapter for Central Intelligence's own ledger. It copies the frozen decision *inputs* (six already-issued model
probabilities per slot) and, later, the settled outcome. It never writes to the ledger and never recomputes a forecast.

Central's own decision is read only as the incumbent benchmark; it is never used as a constituent predictor (no circularity)."""
import json

import configuration as C
from database import read_only
from stats import digest


class SourceError(Exception):
    pass


def valid_body(body):
    """Return (inputs, problem). A decision with any invalid input is skipped and reported, never repaired."""
    try:
        inputs = body["inputs"]
        for m in C.MEMBERS:
            x = inputs[m]
            p, v, issued = x["p"], x["v"], x["issued"]
            if type(p) not in (int, float) or not 0 <= p <= 1 or p != p:
                return None, f"{m}: invalid probability"
            if type(v) is not int or type(issued) is not int:
                return None, f"{m}: invalid version or issue time"
        if type(body["p"]) not in (int, float) or not 0 <= body["p"] <= 1:
            return None, "recorded combined probability invalid"
        if not isinstance(body["weights"], dict) or not isinstance(body["samples"], dict):
            return None, "recorded weights missing"
        return {m: dict(p=float(inputs[m]["p"]), v=inputs[m]["v"], issued=inputs[m]["issued"]) for m in C.MEMBERS}, None
    except (KeyError, TypeError):
        return None, "decision body is missing required fields"


class CentralSource:
    def __init__(self, paths):
        self.paths = paths

    def read(self, since_slot=None, limit=600):
        """Return (decisions, health). `decisions` are bounded to `limit` rows per asset, newest slots last."""
        health = dict(source="central", status="ok", latest_source_ms=None, detail=None, skipped=[])
        out = []
        try:
            with read_only(self.paths.central_ledger) as db:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "decisions" not in tables:
                    raise SourceError("decisions table not found (source schema changed?)")
                cols = [r[1] for r in db.execute("PRAGMA table_info(decisions)")]
                if cols != ["c", "i", "at", "body", "y", "scored"]:
                    raise SourceError(f"unexpected decisions schema {cols}")
                for asset in C.ASSETS:
                    rows = db.execute("SELECT c,i,at,body,y,scored FROM decisions WHERE c=? AND (i>=? OR y IS NULL) ORDER BY i DESC LIMIT ?",
                                      (asset, -1 if since_slot is None else since_slot, limit)).fetchall()
                    for r in reversed(rows):
                        try:
                            body = json.loads(r["body"])
                        except (TypeError, ValueError):
                            health["skipped"].append((r["c"], r["i"], "body is not JSON"))
                            continue
                        inputs, problem = valid_body(body)
                        if problem:
                            health["skipped"].append((r["c"], r["i"], problem))
                            continue
                        if r["y"] not in (None, 0, 1):
                            health["skipped"].append((r["c"], r["i"], "outcome not binary"))
                            continue
                        out.append(dict(asset=r["c"], slot=r["i"], at=r["at"], inputs=inputs, inputs_digest=digest(inputs),
                                        central_p=float(body["p"]), central_decision=str(body["decision"]), central_weights=body["weights"],
                                        central_samples=body["samples"], y=r["y"], scored=r["scored"]))
                        health["latest_source_ms"] = max(health["latest_source_ms"] or 0, r["at"])
        except FileNotFoundError:
            health.update(status="unavailable", detail="Central ledger not found")
        except SourceError as err:
            health.update(status="schema_changed", detail=str(err))
        except Exception as err:
            health.update(status="error", detail=f"{type(err).__name__}: {err}")
        return out, health

    def orders(self, limit=800):
        """Central's own paper orders (read-only). Used only to reuse Central's recorded entries, exits and funding as the reference for
        counterfactual net paper performance; never to change an order. Returns (orders, health)."""
        out, health = [], dict(status="ok", detail=None)
        try:
            with read_only(self.paths.central_ledger) as db:
                tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if "orders" not in tables:
                    return [], dict(status="unavailable", detail="Central has no orders table yet")
                cols = [r[1] for r in db.execute("PRAGMA table_info(orders)")]
                need = ["model", "coin", "start", "p", "status", "entry", "exit", "pnl"]
                if any(c not in cols for c in need):
                    return [], dict(status="schema_changed", detail=f"unexpected orders schema {cols}")
                for r in db.execute("SELECT model,coin,start,p,status,entry,exit,pnl FROM orders WHERE model='Central' AND status='closed' ORDER BY start DESC LIMIT ?", (limit,)):
                    try:
                        out.append(dict(asset=r["coin"], start=r["start"], p=float(r["p"]), entry=json.loads(r["entry"]), exit=json.loads(r["exit"]), pnl=float(r["pnl"])))
                    except (TypeError, ValueError, KeyError):
                        health["detail"] = "some closed orders were skipped because they could not be parsed"
        except FileNotFoundError:
            return [], dict(status="unavailable", detail="Central ledger not found")
        except Exception as err:
            return [], dict(status="error", detail=f"{type(err).__name__}: {err}")
        return list(reversed(out)), health
