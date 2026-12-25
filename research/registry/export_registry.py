"""Isolated, read-only analytical model registry exporter.

    python3 -I export_registry.py --ml-root ~/trackb-ml --validation-root ~/track-b-validation \
        --out ~/jev-lab/research/runtime/registry

Reads the autonomous ML engine and the frozen validation pipeline strictly read-only, combines them with the
curated definitions and the imported historical evidence, and publishes versioned JSON snapshots with atomic
renames. It never writes into any source directory, never starts research or training, and on any failure
leaves the previously published snapshot untouched (only exporter_status.json is updated).
"""
import gzip
import argparse
import hashlib
import json
import os
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analytics  # noqa: E402
import compose  # noqa: E402
import sources  # noqa: E402

SCHEMA = 1
EXPORTER_VERSION = "1.0.0"
ID_OK = set("abcdefghijklmnopqrstuvwxyz0123456789-_")


def stamp(now):
    return now.strftime("%Y-%m-%dT%H:%M:%SZ")


def envelope(now, key, payload):
    return {"schema_version": SCHEMA, "generated_at": stamp(now), key: payload}


def atomic_write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(doc, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return hashlib.sha256(body.encode()).hexdigest(), len(body)


def source_report(now, ml, val_raw, ml_root, val_root, struct=None):
    out = []
    s = (ml or {}).get("status")
    age = sources.age_seconds((s or {}).get("asof"), now)
    out.append(dict(id="ml_engine_status", label="Autonomous ML engine status", path_label="trackb-ml/state/status.json", observed_at=(s or {}).get("asof"),
                    age_seconds=age, stale_after_seconds=3 * 3600, state="unavailable" if not s else "stale" if age is None or age > 3 * 3600 else "fresh"))
    db = (ml or {}).get("db")
    runs = (db or {}).get("runs", [])
    last = sources.iso(runs[-1]["at"]) if runs else None
    a2 = sources.age_seconds(last, now)
    out.append(dict(id="ml_engine_db", label="Autonomous ML engine database", path_label="trackb-ml/state/research.sqlite", observed_at=last, age_seconds=a2,
                    stale_after_seconds=3 * 3600, state="unavailable" if not db else "stale" if a2 is None or a2 > 3 * 3600 else "fresh"))
    v = (val_raw or {}).get("status")
    a3 = sources.age_seconds((v or {}).get("asof"), now)
    out.append(dict(id="validation_status", label="Independent validation status", path_label="track-b-validation/validation_local/status.json", observed_at=(v or {}).get("asof"),
                    age_seconds=a3, stale_after_seconds=2 * 3600, state="unavailable" if not v else "stale" if a3 is None or a3 > 2 * 3600 else "fresh"))
    if struct is not None:
        g = ((struct.get("registry") or {}).get("generated_at"))
        a4 = sources.age_seconds(g, now)
        out.append(dict(id="structure_engine_registry", label="Market structure engine registry", path_label="trackb-structure/state/registry.json", observed_at=g, age_seconds=a4,
                        stale_after_seconds=3 * 3600, state="unavailable" if not g else "stale" if a4 is None or a4 > 3 * 3600 else "fresh"))
    return out


def build(args, now):
    models, tax, hist = compose.load_definitions(args.definitions)
    ml = sources.ml_engine(args.ml_root, now, with_journal=not args.no_journal) if args.ml_root else None
    val_raw = sources.validation(args.validation_root, now) if args.validation_root else None
    struct = sources.structure_engine(args.structure_root, now) if getattr(args, "structure_root", None) else None
    rows, details, predictions = compose.build_models(models, tax, hist, ml, val_raw, now, struct)
    for r in rows:
        assert set(r["id"]) <= ID_OK, r["id"]
    ml_doc = compose.build_ml_engine(ml, now)
    val_doc = compose.build_validation(val_raw, now)
    summary = analytics.build_summary(rows, details, tax, hist, now)
    improvement = analytics.build_improvement(rows, details, predictions, ml_doc if ml_doc.get("state") == "ok" else None, hist, now)
    srcs = source_report(now, ml, val_raw, args.ml_root, args.validation_root, struct)
    summary["sources"] = srcs
    summary["stale_sources"] = [s["id"] for s in srcs if s["state"] != "fresh"]
    summary["historical_import"] = dict(imported_at=hist.get("imported_at"), dataset=hist.get("dataset"), evaluations=len(hist.get("evaluations", [])),
                                        rejected_runs=hist.get("rejected_runs", []), not_imported=hist.get("not_imported", []))
    return rows, details, predictions, ml_doc, val_doc, summary, improvement, srcs


def attach_history(args, details, summary):
    base = Path(args.definitions or Path(__file__).resolve().parent) / "historical"
    index = base / "origins/index.json"
    if not index.is_file():
        return {}
    meta = json.loads(index.read_bytes())
    if hashlib.sha256((base / "historical_evidence.json").read_bytes()).hexdigest() != meta["evidence"]:
        raise ValueError("Historical scorecard changed")
    entries = {}
    for mid, info in meta["files"].items():
        m = details[mid]["mistakes"]
        if m["state"] != "not_imported" or not set(mid) <= ID_OK:
            raise ValueError("Historical adapter mismatch")
        file = index.parent / (mid + ".json.gz")
        if hashlib.sha256(file.read_bytes()).hexdigest() != info["sha256"]:
            raise ValueError("Invalid historical ledger")
        entries[mid] = (file, info)
        m.update(state="historical", historical_count=info["n"],
                 note=f"{info['n']:,} retrospective forecasts. Simulated issue times. Excluded from live learning statistics.")
    imp = summary["historical_import"]
    imp["not_imported"] = [x for x in imp["not_imported"] if "origins.jsonl" not in x]
    imp["historical_forecasts"] = sum(info["n"] for _, info in entries.values())
    return entries


def publish(out_dir, now, docs, entries=None):
    """docs: {relative_path: (kind, payload)}. Writes everything, then the manifest last."""
    files = {}
    for mid, (file, info) in (entries or {}).items():
        rel = f"predictions/{mid}.json"
        dest = out_dir / rel
        with gzip.open(file) as f:
            raw = f.read(8 << 20)
        if len(raw) >= (8 << 20) - 256:
            raise ValueError("Oversized history")
        # Stable timestamps keep static history out of routine snapshot rewrites.
        stamp_at = datetime.fromtimestamp(file.stat().st_mtime, timezone.utc)
        body = json.dumps(envelope(stamp_at, "items", None), separators=(",", ":"))[:-5].encode() + raw + b"}"
        digest = hashlib.sha256(body).hexdigest()
        if not dest.exists() or hashlib.sha256(dest.read_bytes()).hexdigest() != digest:
            values = json.loads(raw)
            if len(values) != info["n"] or not all(r.get("historical") for r in values):
                raise ValueError("Invalid history rows")
            actual, _ = atomic_write(dest, envelope(stamp_at, "items", values))
            if actual != digest:
                raise ValueError("Encoding mismatch")
        files[rel] = dict(sha256=digest, bytes=len(body))
    for rel, (key, payload) in docs.items():
        digest, size = atomic_write(out_dir / rel, envelope(now, key, payload))
        files[rel] = dict(sha256=digest, bytes=size)
    manifest = dict(exporter_version=EXPORTER_VERSION, files=files)
    atomic_write(out_dir / "manifest.json", envelope(now, "data", manifest))


def run(args, now=None):
    now = now or datetime.now(timezone.utc)
    out_dir = Path(args.out)
    status_path = out_dir / "exporter_status.json"
    try:
        rows, details, predictions, ml_doc, val_doc, summary, improvement, srcs = build(args, now)
        entries = attach_history(args, details, summary)
        docs = {"summary.json": ("data", summary), "models.json": ("items", rows), "ml_engine.json": ("data", ml_doc),
                "validation.json": ("data", val_doc), "improvement.json": ("data", improvement)}
        # Operations document: on by default when a source root is given (home = its parent), so the existing timer
        # command line needs no change. --no-ops disables it; the exporter stays read-only either way.
        ops_home = getattr(args, "ops_home", None) or (None if getattr(args, "no_ops", False) or not args.ml_root else str(Path(args.ml_root).resolve().parent))
        if ops_home:
            import ops
            docs["ops.json"] = ("data", ops.collect(now, ops_home))
        for r in rows:
            docs[f"models/{r['id']}.json"] = ("data", details[r["id"]])
            if r["id"] in predictions:
                docs[f"predictions/{r['id']}.json"] = ("items", predictions[r["id"]])
        if args.dry_run:
            print(json.dumps({k: len(json.dumps(v[1])) for k, v in docs.items()}, indent=1))
            return 0
        publish(out_dir, now, docs, entries)
        atomic_write(status_path, envelope(now, "data", dict(state="ok", last_attempt_at=stamp(now), last_success_at=stamp(now), error=None, exporter_version=EXPORTER_VERSION,
                                                              models=len(rows), files=len(docs) + 1)))
        return 0
    except Exception as exc:  # previous snapshot stays; record the failure
        prev = {}
        try:
            prev = json.loads(status_path.read_text()).get("data", {})
        except (OSError, ValueError):
            pass
        try:
            atomic_write(status_path, envelope(now, "data", dict(state="error", last_attempt_at=stamp(now), last_success_at=prev.get("last_success_at"),
                                                                  error=f"{type(exc).__name__}: {exc}"[:400], exporter_version=EXPORTER_VERSION)))
        except OSError:
            pass
        traceback.print_exc()
        return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ml-root")
    ap.add_argument("--validation-root")
    ap.add_argument("--structure-root", help="Market structure engine root (trackb-structure).")
    ap.add_argument("--out", required=True)
    ap.add_argument("--definitions", help="Alternate directory holding definitions/ and historical/ (extensibility, tests).")
    ap.add_argument("--ops-home", help="Home directory to inspect for worker health, data coverage and Track A status (read-only).")
    ap.add_argument("--no-ops", action="store_true", help="Do not publish ops.json (workers, coverage, Track A status).")
    ap.add_argument("--no-journal", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="Compose and print sizes; write nothing.")
    ap.add_argument("--now", help="ISO time override (tests).")
    args = ap.parse_args(argv)
    now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else None
    return run(args, now)


if __name__ == "__main__":
    sys.exit(main())
