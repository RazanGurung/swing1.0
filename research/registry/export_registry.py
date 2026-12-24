"""Isolated, read-only analytical model registry exporter.

    python3 -I export_registry.py --ml-root ~/trackb-ml --validation-root ~/track-b-validation \
        --out ~/jev-lab/research/runtime/registry

Reads the autonomous ML engine and the frozen validation pipeline strictly read-only, combines them with the
curated definitions and the imported historical evidence, and publishes versioned JSON snapshots with atomic
renames. It never writes into any source directory, never starts research or training, and on any failure
leaves the previously published snapshot untouched (only exporter_status.json is updated).
"""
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


def publish(out_dir, now, docs):
    """docs: {relative_path: (kind, payload)}. Writes everything, then the manifest last."""
    files = {}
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
        docs = {"summary.json": ("data", summary), "models.json": ("items", rows), "ml_engine.json": ("data", ml_doc),
                "validation.json": ("data", val_doc), "improvement.json": ("data", improvement)}
        for r in rows:
            docs[f"models/{r['id']}.json"] = ("data", details[r["id"]])
            if r["id"] in predictions:
                docs[f"predictions/{r['id']}.json"] = ("items", predictions[r["id"]])
        if args.dry_run:
            print(json.dumps({k: len(json.dumps(v[1])) for k, v in docs.items()}, indent=1))
            return 0
        publish(out_dir, now, docs)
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
    ap.add_argument("--no-journal", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="Compose and print sizes; write nothing.")
    ap.add_argument("--now", help="ISO time override (tests).")
    args = ap.parse_args(argv)
    now = datetime.fromisoformat(args.now.replace("Z", "+00:00")) if args.now else None
    return run(args, now)


if __name__ == "__main__":
    sys.exit(main())
