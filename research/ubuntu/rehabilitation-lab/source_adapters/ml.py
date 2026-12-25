"""Read-only adapter for the directional ML streams (BTC/ETH x price/activity/combined x raw/adjusted).

Reads, never writes:
  ml-evaluation/state/models.db     replay-verified live/frozen predictions, features, outcomes (pairs)
  trackb-ml/state/research.sqlite   fitted versions + decisions (selected / flags / challenger) and candle bars
  trackb-ml/ml/design.json          verified against the pinned definition
  ml-evaluation/state/report.json   the evaluator's own published verdicts (preserved, never rewritten)
"""
import json

from configuration import ASSETS, B, BASE, ML_FAMILY_COLUMNS, ML_FEATURES, ML_KEYS, ML_TRAIN, ML_FOLD
from database import read_only
from source_adapters import ml_model
from source_adapters.base import Opp, Stream, SourceError

PINNED_DESIGN = {"train": ML_TRAIN, "fold": ML_FOLD, "families": ML_FAMILY_COLUMNS, "features": list(ML_FEATURES)}


def stream_id(asset, key):
    return f"ml-direction-{asset.lower()}:{key}"


class MlSource:
    name = "ml"

    def __init__(self, paths):
        self.paths = paths
        self._samples = {}
        self._repro = {}

    # -- health ------------------------------------------------------------------------------
    def check(self):
        problems = []
        for label, p in (("ml-evaluation models.db", self.paths.ml_models_db),
                         ("trackb-ml research.sqlite", self.paths.ml_research_db)):
            if not p.exists():
                problems.append(f"{label} not found")
        if self.paths.ml_design.exists():
            try:
                d = json.loads(self.paths.ml_design.read_text())
                cols = {k: list(v) for k, v in d.get("families", {}).items()}
                if (d.get("train"), d.get("fold")) != (ML_TRAIN, ML_FOLD) or cols != {k: list(v) for k, v in ML_FAMILY_COLUMNS.items()} \
                        or list(d.get("features", [])) != list(ML_FEATURES):
                    problems.append("ML design.json no longer matches the pinned model definition")
            except (OSError, ValueError) as err:
                problems.append(f"ML design.json unreadable: {err}")
        else:
            problems.append("ML design.json not found")
        return problems

    # -- reading ------------------------------------------------------------------------------
    def read(self, check_refit=False):
        """Returns (streams, meta). Missing/incompatible sources raise SourceError (never fabricated).

        check_refit replays the parent fit (CPU heavy) and is only requested by the daily diagnosis job."""
        problems = self.check()
        if not self.paths.ml_models_db.exists():
            raise SourceError("; ".join(problems) or "ML evaluation database missing")
        streams, meta = [], {"source": "ml", "problems": problems, "rows": 0, "latest_source_ms": None, "incidents": []}
        with read_only(self.paths.ml_models_db) as ev:
            tables = {r[0] for r in ev.execute("select name from sqlite_master where type='table'")}
            if not {"pairs", "versions"} <= tables:
                raise SourceError("ML evaluation schema changed: pairs/versions tables missing")
            cols = {r[1] for r in ev.execute("pragma table_info(pairs)")}
            need = {"a", "i", "v", "issued", "live", "features", "y", "pay"}
            if not need <= cols:
                raise SourceError("ML evaluation pairs schema changed: missing " + ",".join(sorted(need - cols)))
            pairs = ev.execute("select a,i,v,issued,live,frozen,features,y,pay from pairs order by a,i").fetchall()
            versions = {a: [dict(r) for r in ev.execute("select v,created,reason,flags,selected,last from versions where a=? order by v", (a,))]
                        for a in ASSETS}
            meta["incidents"] = [r[0] for r in ev.execute("select msg from incidents")] if "incidents" in tables else []
            run = ev.execute("select max(at) from runs").fetchone() if "runs" in tables else None
            meta["latest_source_ms"] = run[0] if run and run[0] else None
        meta["rows"] = len(pairs)
        decisions = self._decisions()
        existing = self._existing_verdicts()
        by = {}
        for r in pairs:
            live = json.loads(r["live"])
            x = tuple(json.loads(r["features"])) if r["features"] else None
            pay = json.loads(r["pay"]) if r["pay"] else None
            for key in ML_KEYS:
                if key not in live:
                    continue
                by.setdefault((r["a"], key), []).append(
                    Opp(slot=r["i"], issued_ms=r["issued"], version=r["v"], p=float(live[key]), base=float(live["frequency"]),
                        x=x, y=r["y"], pay=pay))
        for asset in ASSETS:
            vs = versions.get(asset) or []
            if not vs:
                continue
            latest = vs[-1]["v"]
            for key in ML_KEYS:
                opps = by.get((asset, key), [])
                dec = decisions.get(asset, {}).get(latest)
                fam = key.replace("_adjusted", "")
                decision = None
                if dec:
                    decision = dict(version=latest, selected=dec.get("selected"), flags=dec.get("flags", []),
                                    challenger=dec.get("challenger"),
                                    rejected=bool(dec.get("flags")) and dec.get("selected") == BASE and dec.get("challenger") == key)
                st = Stream(model_id=stream_id(asset, key), family="ml_direction", asset=asset, source="ml",
                            label=f"{asset} {fam} {'probability-adjusted ' if key.endswith('_adjusted') else ''}direction model",
                            key=key, version=latest, opps=sorted(opps, key=lambda o: o.slot),
                            registry_id=f"ml-direction-{asset.lower()}", decision=decision,
                            existing_verdict=existing.get((asset, key)), latest_source_ms=meta["latest_source_ms"])
                st.refit_supported = self.refit_ok(asset, latest) if check_refit else False
                streams.append(st)
        return streams, meta

    def _decisions(self):
        out = {}
        if not self.paths.ml_research_db.exists():
            return out
        try:
            with read_only(self.paths.ml_research_db) as db:
                for a, v, body in db.execute("select a,v,body from versions order by a,v"):
                    m = json.loads(body)
                    out.setdefault(a, {})[v] = dict(selected=m.get("selected"), flags=m.get("flags", []),
                                                     challenger=m.get("challenger"), last=m.get("last"), models=m.get("models"))
        except Exception:
            return {}
        return out

    def _existing_verdicts(self):
        out = {}
        try:
            report = json.loads(self.paths.ml_report.read_text())
        except (OSError, ValueError):
            return out
        for it in report.get("items", []):
            last = it.get("last") or {}
            out[(it.get("asset"), it.get("model"))] = dict(verdict=last.get("verdict"), review_start=last.get("start"),
                                                           progress=(it.get("progress") or {}).get("verdict"))
        return out

    # -- samples for refit candidates -------------------------------------------------------------
    def samples(self, asset, cut_slot):
        k = (asset, cut_slot)
        if k in self._samples:
            return self._samples[k]
        if not self.paths.ml_research_db.exists():
            raise SourceError("trackb-ml research database missing")
        with read_only(self.paths.ml_research_db) as db:
            rows = [(i, seen, json.loads(bar)) for i, seen, bar in
                    db.execute("select i,seen,bar from bars where a=? order by i", (asset,))]
        seed = self.paths.ml_seed if self.paths.ml_seed.exists() else None
        out = ml_model.load_samples(rows, seed, asset, cut_slot)
        self._samples[k] = out
        return out

    def refit_ok(self, asset, version):
        """Refit-type interventions are only enabled when this mirror reproduces the parent's own fit."""
        k = (asset, version)
        if k in self._repro:
            return self._repro[k][0]
        try:
            dec = self._decisions().get(asset, {}).get(version)
            if not dec or not dec.get("models") or dec.get("last") is None:
                self._repro[k] = (False, "parent version body unavailable")
            else:
                rows = self.samples(asset, dec["last"] + 4)
                self._repro[k] = ml_model.reproduce(rows, dec["models"], dec["last"])
        except Exception as err:  # unreadable / absent source: refit simply stays disabled
            self._repro[k] = (False, f"{type(err).__name__}: {err}")
        return self._repro[k][0]

    def repro_detail(self, asset, version):
        return self._repro.get((asset, version), (False, "not checked"))[1]

    def replay_stream(self, stream, n_blocks):
        """Historical out-of-sample replay as a Stream (evidence mode HISTORICAL_REPLAY) for diagnosis of rejected models."""
        from dataclasses import replace
        rows = self.samples(stream.asset, max((o.slot for o in stream.opps), default=0) + 4 if stream.opps else 10 ** 9)
        out = ml_model.replay(rows, stream.key, n_blocks)
        opps = [Opp(slot=s, issued_ms=0, version=0, p=p, base=b, x=tuple(x), y=y) for s, x, y, p, b in out]
        return replace(stream, opps=opps, supported=stream.supported)
