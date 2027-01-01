"""One atomic, read-only summary for the dashboard and the API. Everything is read from the replay database; nothing is computed that is not recorded, and an empty database publishes
an explicit NO_DATA state instead of zeros. Every section carries its evidence label so a historical, simulated or synthetic number can never be read as live performance."""
import json
import os
import tempfile
from pathlib import Path

from . import config as C

LABELS = dict(
    coverage="HISTORICAL RESEARCH: what the canonical stores contain",
    experiments="HISTORICAL RESEARCH / SIMULATED PORTFOLIO: replay of recorded candles, never live paper trading",
    outcomes="SIMULATED PORTFOLIO: LEVEL_1 outcomes are conservative/optimistic bounds, not point results",
    parity="HISTORICAL-TO-LIVE PARITY: how well replay reproduces recorded live behaviour",
    verification="HISTORICAL RESEARCH: replay can never supply the 16 prospective weeks; PROSPECTIVE SHADOW EVIDENCE is separate",
)


def build(db, protocol, proto_sha, now_ms, sources_status=None):
    q = lambda sql, *a: [dict(zip([c[0] for c in cur.description], r)) for cur in [db.execute(sql, a)] for r in cur.fetchall()]
    cov = q("SELECT run_id,as_of_ms,created_ms,summary FROM rp_coverage_runs ORDER BY created_ms DESC LIMIT 1")
    exps = q("SELECT experiment_id,kind,evidence_class,random_seed,created_ms,body FROM rp_experiments ORDER BY created_ms,experiment_id")
    for e in exps:
        e["decisions"] = db.execute("SELECT count(*) FROM rp_decisions WHERE experiment_id=?", (e["experiment_id"],)).fetchone()[0]
        e["by_level"] = {r[0]: dict(decisions=r[1]) for r in db.execute("SELECT evidence_level,count(*) FROM rp_decisions WHERE experiment_id=? GROUP BY evidence_level", (e["experiment_id"],))}
        e["outcomes"] = q("SELECT evidence_level,count(*) n,sum(pnl_conservative) pnl_conservative,sum(pnl_optimistic) pnl_optimistic,sum(pnl_confirmed) pnl_confirmed FROM rp_outcomes WHERE experiment_id=? GROUP BY evidence_level", e["experiment_id"])
        e["invalidated"] = db.execute("SELECT count(*) FROM rp_incidents WHERE experiment_id=? AND invalidates=1", (e["experiment_id"],)).fetchone()[0] > 0
        e["body"] = json.loads(e["body"])
    parity = q("SELECT parity_run_id,mode,as_of_ms,summary FROM rp_parity_runs ORDER BY created_ms DESC LIMIT 5")
    gates = q("SELECT parity_run_id,gate,status,reasons,comparable,quarantined FROM rp_parity_gates WHERE parity_run_id IN (SELECT parity_run_id FROM rp_parity_runs ORDER BY created_ms DESC LIMIT 1)")
    findings = q("SELECT finding_id,experiment_id,subject,versus,classification,created_ms FROM rp_findings ORDER BY created_ms DESC LIMIT 100")
    incidents = q("SELECT at_ms,experiment_id,kind,ref,detail,invalidates FROM rp_incidents ORDER BY incident_id DESC LIMIT 100")
    holdout = q("SELECT purpose,count(*) n FROM rp_holdout_access GROUP BY purpose")
    doc = dict(schema="replay-summary-v1", generated_ms=int(now_ms), protocol=protocol["protocol"], protocol_sha=proto_sha, mode="HISTORICAL_RESEARCH_ONLY",
               hard_limits=protocol["hard_limits"], labels=LABELS, stores=sources_status,
               state="NO_DATA" if not (cov or exps) else "OK",
               coverage=(lambda b: b["summary"] | dict(run_id=cov[0]["run_id"], capability_matrix=b["matrix"]))(json.loads(cov[0]["summary"])) if cov else None,
               experiments=exps, parity=dict(runs=parity, latest_gates=gates, note="no aggregate parity score is published; each gate stands alone"),
               verification=dict(findings=findings, holdout_access=holdout), incidents=incidents)
    return doc


SECTIONS = ("summary", "coverage", "experiments", "parity", "verification", "incidents")


def sections(doc):
    """Split the summary into the files the read-only API serves (a fixed allowlist, one document each)."""
    return dict(
        summary={k: doc[k] for k in ("schema", "protocol", "protocol_sha", "mode", "hard_limits", "labels", "stores", "state", "generated_ms")},
        coverage=doc["coverage"] or {"state": "NO_DATA"}, experiments={"items_note": "one entry per immutable experiment", "experiments": doc["experiments"]},
        parity=doc["parity"], verification=doc["verification"], incidents={"incidents": doc["incidents"]})


def _atomic(path, body):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".pub-", suffix=".tmp")
    with os.fdopen(fd, "wb") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def write(doc, directory):
    """Every section is written first, atomically, in the research service's envelope {schema_version, generated_at, data}; the manifest is written LAST with the same generated_at and the
    sha256 of each section, so a reader that sees a manifest newer than a section knows it is looking at a half-finished publication and refuses to mix generations."""
    from datetime import datetime, timezone
    d = Path(directory)
    d.mkdir(parents=True, exist_ok=True)
    at = datetime.fromtimestamp(doc["generated_ms"] / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    shas = {}
    for name, data in sections(doc).items():
        body = (json.dumps(dict(schema_version=1, generated_at=at, data=data), sort_keys=True, indent=1, default=str) + "\n").encode()
        _atomic(d / f"{name}.json", body)
        shas[f"{name}.json"] = C.sha(body)
    manifest = (json.dumps(dict(schema_version=1, generated_at=at, data=dict(files=shas, protocol_sha=doc["protocol_sha"], mode=doc["mode"])), sort_keys=True) + "\n").encode()
    _atomic(d / "manifest.json", manifest)
    return dict(generated_at=at, files=shas, manifest_sha256=C.sha(manifest))
