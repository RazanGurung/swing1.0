"""Autonomous Model Rehabilitation Engine: persistent, recoverable lifecycle orchestration.

One short, bounded execution per timer tick. Each tick decides from stored task state which light/heavy tasks are due, performs
at most a bounded amount of work, checkpoints every stage in its own database, and exits. Nothing here writes to a protected
research database or touches a model, timer, trading path or Central Intelligence."""
import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import configuration as C
import database as D
import resources
from backtesting import historical, splits
from candidates import generator, hypotheses, library
from diagnostics import diagnose as diagnose_mod
from diagnostics import eligibility
from evaluation import pairs, review as review_mod
from evolution import context as ctxmod, failure as failmod, feedback as FB, registry as regmod
from knowledge import memory
from shadow import shadow as shadow_mod
from source_adapters.base import SourceError
from stats import digest
from validation import walk_forward as wf

MIN = 60_000
HOUR = 60 * MIN
INTERVALS = {"monitor": 15 * MIN, "shadow": 5 * MIN, "settle": 15 * MIN, "assess": 6 * HOUR, "diagnose": 24 * HOUR,
             "generate": 24 * HOUR, "review": 15 * MIN, "export": 5 * MIN}
TERMINAL = {C.V_HIST_FAILED, C.V_WF_FAILED, C.V_NO_IMPROVEMENT, C.V_DEGRADED, C.V_INTEGRITY, C.V_SUCCESS, C.V_REJECTED,
            C.V_INCONCLUSIVE}


class Engine:
    def __init__(self, paths, sources, now_fn=None, readings_fn=None, protocol_path=None, export=True):
        self.paths = paths
        self.sources = sources
        self.now = now_fn or (lambda: time.time_ns() // 1_000_000)
        self.readings = readings_fn or (lambda: resources.sample(paths.root))
        self.proto, self.proto_sha = C.load_protocol(protocol_path)
        self.policy = json.loads((Path(__file__).resolve().parent / "protocols" / "correction_policy_v1.json").read_text(encoding="utf-8"))
        protected = [paths.ml_models_db, paths.ml_research_db, paths.analytical_db, paths.evaluation_db]
        self.db = D.open_engine_db(paths.db, protected)
        self.streams = {}
        self.source_status = {}
        self._replay = {}
        self.export_enabled = export
        self._init_protocol()

    def close(self):
        try:
            self.db.close()
        except Exception:
            pass

    # ------------------------------------------------------------------------------ infrastructure
    def _init_protocol(self):
        row = self.db.execute("SELECT sha256,body FROM validation_protocols WHERE version=?", (self.proto["version"],)).fetchone()
        if row is None:
            with D.transaction(self.db):
                self.db.execute("INSERT INTO validation_protocols VALUES(?,?,?,?)",
                                (self.proto["version"], self.proto_sha, C.dump(self.proto), self.now()))
        elif row["sha256"] != self.proto_sha:
            # A changed file must never silently replace a frozen protocol: keep the stored one and flag it.
            self.proto = json.loads(row["body"])
            self.proto_sha = row["sha256"]
            with D.transaction(self.db):
                D.incident(self.db, self.now(), "protocol_file_changed", self.proto["version"],
                           "protocol file differs from the frozen stored copy; stored copy is used")

    def _due(self, task, force=False):
        if force:
            return True
        row = self.db.execute("SELECT last_started_ms FROM task_state WHERE task=?", (task,)).fetchone()
        return row is None or row["last_started_ms"] is None or self.now() - row["last_started_ms"] >= INTERVALS[task]

    def _task(self, task, status, detail=None, started=None):
        now = self.now()
        self.db.execute("""INSERT INTO task_state(task,last_started_ms,last_finished_ms,last_status,detail) VALUES(?,?,?,?,?)
            ON CONFLICT(task) DO UPDATE SET last_started_ms=COALESCE(?,last_started_ms),last_finished_ms=excluded.last_finished_ms,
            last_status=excluded.last_status,detail=excluded.detail""",
                        (task, started or now, now, status, C.dump(detail or {}), started))

    def _ok_to_run_heavy(self, run_id):
        r = self.readings()
        ok, why = resources.decide(r, heavy=True)
        self.db.execute("INSERT INTO resource_usage(run_id,at_ms,loadavg,free_disk_mb,free_mem_mb,db_mb,decision) VALUES(?,?,?,?,?,?,?)",
                        (run_id, self.now(), r["loadavg"], r["free_disk_mb"], r["free_mem_mb"],
                         (self.paths.db.stat().st_size / 1e6) if self.paths.db.exists() else None, "run" if ok else "defer: " + why))
        return ok, why

    def _recover(self, run_id):
        """After a crash or power loss: close abandoned runs and re-queue stages left RUNNING. Completed evidence is untouched."""
        now = self.now()
        with D.transaction(self.db):
            n = self.db.execute("UPDATE engine_runs SET status='ABANDONED',finished_ms=? WHERE status='RUNNING' AND run_id<>?",
                                (now, run_id)).rowcount
            m = self.db.execute("UPDATE cycle_stages SET status='PENDING',failure_reason='abandoned by an interrupted run' "
                                "WHERE status='RUNNING'").rowcount
            if n or m:
                D.audit(self.db, now, "recovered_after_interruption", None, dict(abandoned_runs=n, requeued_stages=m))
        return dict(abandoned_runs=n, requeued_stages=m)

    # ------------------------------------------------------------------------------ main entry
    def run(self, mode="cycle", force=False, trigger="unknown"):
        started = self.now()
        with D.transaction(self.db):
            run_id = self.db.execute("INSERT INTO engine_runs(started_ms,mode,status,software,trigger_source) VALUES(?,?,?,?,?)",
                                     (started, mode, "RUNNING", C.SOFTWARE_VERSION, trigger)).lastrowid
        summary, error = {}, None
        budget = resources.Budget(C.RESOURCES["max_runtime_s"])
        try:
            light_ok, light_why = resources.decide(self.readings(), heavy=False)
            if not light_ok:
                summary["deferred"] = light_why
                with D.transaction(self.db):
                    D.incident(self.db, self.now(), "resource_deferral", "disk", light_why)
                    self.db.execute("UPDATE engine_runs SET finished_ms=?,status='DEFERRED',summary=? WHERE run_id=?",
                                    (self.now(), C.dump(summary), run_id))
                return dict(run_id=run_id, status="COMPLETED", error=None, summary=summary)
            try:
                from diagnostics import mri
                summary["market_regime"] = mri.refresh(self.paths.regime_dir, self.now())["status"]   # optional context; never blocks this engine
            except Exception as err:  # noqa: BLE001
                summary["market_regime"] = f"error: {type(err).__name__}"
            summary["recovered"] = self._recover(run_id)
            ok, why = self._ok_to_run_heavy(run_id)
            summary["heavy_allowed"], summary["resource_note"] = ok, why
            steps = {
                "monitor": lambda: self.monitor(force),
                "assess": lambda: self.assess(force),
                "advance": lambda: self.advance(run_id, ok, budget, force),
                "shadow": lambda: self.shadow_tasks(force),
                "review": lambda: self.reviews(force),
            }
            order = ["monitor", "shadow", "assess", "advance", "review"] if mode in ("cycle", "all") else ([] if mode in ("export", "status") else [mode])
            for name in order:
                if budget.exhausted():
                    summary[name] = "skipped: run-time budget exhausted"
                    continue
                try:
                    summary[name] = steps[name]()
                except SourceError as err:
                    summary[name] = f"deferred: {err}"
                    with D.transaction(self.db):
                        D.incident(self.db, self.now(), "source_unavailable", name, str(err)[:300])
            if self.export_enabled and mode in ("cycle", "all", "export"):
                from reporting import export
                summary["export"] = export.publish(self.db, self.paths, self.now(), self.proto, self.source_status)
            status = "COMPLETED"
        except Exception as err:  # keep the engine alive across ticks; the run is recorded as failed
            status, error = "FAILED", f"{type(err).__name__}: {err}"
            with D.transaction(self.db):
                D.incident(self.db, self.now(), "engine_error", mode, error[:300])
        with D.transaction(self.db):
            self.db.execute("UPDATE engine_runs SET finished_ms=?,status=?,summary=?,error=? WHERE run_id=?",
                            (self.now(), status, C.dump(summary), error, run_id))
        return dict(run_id=run_id, status=status, error=error, summary=summary)

    # ------------------------------------------------------------------------------ 1. monitoring
    def monitor(self, force=False):
        record = self._due("monitor", force)
        started = self.now()
        out = {}
        self.streams = {}
        for name, src in self.sources.items():
            try:
                streams, meta = src.read()
            except (SourceError, FileNotFoundError, OSError) as err:
                self.source_status[name] = dict(status="ERROR", error=str(err)[:300], at=started)
                with D.transaction(self.db):
                    self.db.execute("INSERT INTO source_snapshots(source,taken_ms,status,problems) VALUES(?,?,?,?)",
                                    (name, started, "ERROR", C.dump([str(err)[:300]])))
                    D.incident(self.db, started, "source_unavailable", name, str(err)[:300])
                out[name] = "ERROR"
                continue
            for s in streams:
                self.streams[s.model_id] = s
            self.source_status[name] = dict(status="OK", rows=meta.get("rows"), latest_source_ms=meta.get("latest_source_ms"),
                                            problems=meta.get("problems", []), incidents=meta.get("incidents", []), at=started)
            with D.transaction(self.db):
                if record:
                    self.db.execute("INSERT INTO source_snapshots(source,taken_ms,status,latest_source_ms,rows_seen,problems,digest) "
                                "VALUES(?,?,?,?,?,?,?)", (name, started, "OK", meta.get("latest_source_ms"), meta.get("rows"),
                                                         C.dump(meta.get("problems", []) + meta.get("incidents", [])),
                                                         digest([len(streams), meta.get("rows")])))
                for s in streams:
                    self.db.execute("INSERT OR IGNORE INTO models VALUES(?,?,?,?,?,?,1,?)",
                                    (s.model_id, s.family, s.asset, s.source, s.registry_id, s.label, started))
                    self.db.execute("INSERT OR IGNORE INTO model_versions VALUES(?,?,?,?,?,?,?)",
                                    (s.model_id, s.version, digest(s.decision), None, C.dump(s.decision), None, started))
            out[name] = len(streams)
        if record:
            with D.transaction(self.db):
                self.db.execute("INSERT INTO monitoring_runs(at_ms,models,counts) VALUES(?,?,?)",
                                (started, len(self.streams), C.dump(out)))
                self._task("monitor", "OK" if all(v != "ERROR" for v in out.values()) else "PARTIAL", out, started)
        return out

    def _ensure_streams(self):
        if not self.streams:
            self.monitor(force=True)

    # ------------------------------------------------------------------------------ 2. eligibility
    def _ctx(self, s, now):
        ev = self.proto["eligibility"]
        cycles = self.db.execute("SELECT stage,status,outcome,completed_ms FROM rehabilitation_cycles WHERE model_id=?", (s.model_id,)).fetchall()
        closed = [c for c in cycles if c["stage"] == "CLOSED"]
        # Only a genuine scientific failure counts toward the repeated-failure pause and the cooldown. A cycle that ended because no
        # approved intervention existed, no new information was available, or infrastructure/data problems stopped it tested nothing.
        failed = [c for c in closed if c["outcome"] != C.V_SUCCESS and failmod.counts_toward_pause(c["outcome"], self.policy)]
        tested = [c for c in cycles if failmod.classify_outcome(c["outcome"]) in (None, failmod.SCIENTIFIC) or c["stage"] != "CLOSED"]
        last = max((c["completed_ms"] or 0 for c in failed), default=0)
        src = self.source_status.get(s.source, {})
        stale = False
        if src.get("latest_source_ms"):
            stale = now - src["latest_source_ms"] > ev["stale_source_hours"] * HOUR
        refit = self._refit_status(s)
        strategies = list(C.POST_HOC) + (list(C.REFIT) if refit else [])
        return dict(open_cycle=any(c["stage"] != "CLOSED" for c in cycles), failed_cycles=len(failed), total_cycles=len(tested),
                    pause=regmod.active_pause(self.db, s.model_id, s.version, len(s.labeled), now),
                    cooling_until_ms=(last + self.proto["candidate_budget"]["cooldown_days_after_failure"] * C.DAY) if failed and last else None,
                    source_problems=[p for p in src.get("problems", []) if s.asset in p or s.key in p][:3],
                    source_stale=stale, strategies=strategies, replay_available=bool(refit and s.source == "ml"))

    def _refit_status(self, s):
        """Whether the pinned ML mirror reproduces the parent fit. Cached in task_state; recomputed daily only when resources allow."""
        if s.source != "ml":
            return False
        src = self.sources.get("ml")
        if not hasattr(src, "refit_ok"):
            return False
        task = f"refit:{s.asset}:{s.version}"
        row = self.db.execute("SELECT detail FROM task_state WHERE task=?", (task,)).fetchone()
        if row:
            return json.loads(row["detail"]).get("ok", False)
        ok, _ = resources.decide(self.readings(), heavy=True)
        if not ok:
            return False
        result = src.refit_ok(s.asset, s.version)
        with D.transaction(self.db):
            self.db.execute("INSERT OR REPLACE INTO task_state VALUES(?,?,?,?,?)",
                            (task, self.now(), self.now(), "OK", C.dump(dict(ok=result, detail=src.repro_detail(s.asset, s.version)))))
        return result

    def assess(self, force=False):
        if not self._due("assess", force):
            return "not due"
        self._ensure_streams()
        now = self.now()
        counts, created = {}, 0
        for s in self.streams.values():
            s.refit_supported = self._refit_status(s)
            a = eligibility.assess(s, self.proto, now, self._ctx(s, now))
            counts[a["classification"]] = counts.get(a["classification"], 0) + 1
            with D.transaction(self.db):
                self.db.execute("INSERT OR IGNORE INTO eligibility_assessments(model_id,version,assessed_ms,classification,reason,evidence,"
                                "evidence_digest,protocol) VALUES(?,?,?,?,?,?,?,?)",
                                (s.model_id, s.version, now, a["classification"], a["reason"], C.dump(a["evidence"]), a["digest"],
                                 self.proto["version"]))
                if a["eligible"]:
                    created += self._open_cycle(s, a, now)
        for name, st in self.source_status.items():
            if st["status"] == "ERROR":
                for m in self.db.execute("SELECT model_id,family FROM models WHERE source=?", (name,)).fetchall():
                    with D.transaction(self.db):
                        v = self.db.execute("SELECT max(version) FROM model_versions WHERE model_id=?", (m["model_id"],)).fetchone()[0] or 0
                        self.db.execute("INSERT OR IGNORE INTO eligibility_assessments(model_id,version,assessed_ms,classification,reason,"
                                        "evidence,evidence_digest,protocol) VALUES(?,?,?,?,?,?,?,?)",
                                        (m["model_id"], v, now, C.WAITING_FOR_DATA, f"source '{name}' is unavailable: {st['error']}",
                                         C.dump(dict(source_error=st["error"])), digest([name, st["error"], now // (6 * HOUR)]),
                                         self.proto["version"]))
        try:
            if not FB.enabled(self.paths):
                fb = dict(status="DISABLED", reason="the operator switch configuration/specialist_feedback.enabled is absent", new=0)
            else:
                with D.transaction(self.db):
                    fb = FB.intake(self.db, now, getattr(self.paths, "promotion_db", None))
        except Exception as e:   # optional context: a missing or unreadable promotion store never blocks assessment
            fb = dict(status="ERROR", reason=str(e)[:200], new=0)
            with D.transaction(self.db):
                D.incident(self.db, now, "feedback_intake_failed", None, fb)
        with D.transaction(self.db):
            self._task("assess", "OK", dict(counts, cycles_opened=created, feedback=fb))
        return dict(counts, cycles_opened=created, feedback=fb)

    def _open_cycle(self, s, a, now):
        cid = "C-" + digest([s.model_id, s.version, a["digest"]])[:12]
        if self.db.execute("SELECT 1 FROM rehabilitation_cycles WHERE cycle_id=?", (cid,)).fetchone():
            return 0
        if self.db.execute("SELECT 1 FROM rehabilitation_cycles WHERE model_id=? AND stage<>'CLOSED'", (s.model_id,)).fetchone():
            return 0
        self.db.execute("INSERT INTO rehabilitation_cycles(cycle_id,model_id,version,stage,status,started_ms,provenance,evidence_digest) "
                        "VALUES(?,?,?,?,?,?,?,?)", (cid, s.model_id, s.version, "FAILURE_DIAGNOSIS", "PENDING", now, "AUTONOMOUS", a["digest"]))
        for stage in ("MONITORING", "UNDERPERFORMANCE_DETECTED", "ELIGIBILITY_CHECK"):
            self.db.execute("INSERT INTO cycle_stages VALUES(?,?,?,?,?,?,?,?,?,?)",
                            (cid, stage, "COMPLETED", now, now, C.dump(dict(assessment_digest=a["digest"])),
                             C.dump(dict(classification=a["classification"], base=a["base_classification"], reason=a["reason"],
                                         evidence_mode=a["evidence"].get("evidence_mode", "FORWARD"))), None, self.proto["version"],
                             C.SOFTWARE_VERSION))
        lab = [o.slot for o in s.labeled]
        if lab:
            splits.record_exposure(self.db, now, s.model_id, lab[0], lab[-1], "monitoring", cid)
        D.audit(self.db, now, "cycle_opened", cid, dict(model=s.model_id, version=s.version, reason=a["reason"]))
        return 1

    # ------------------------------------------------------------------------------ 3. cycle advancement
    def open_cycles(self):
        return self.db.execute("SELECT * FROM rehabilitation_cycles WHERE stage<>'CLOSED' ORDER BY started_ms").fetchall()

    def advance(self, run_id, heavy_ok, budget, force=False):
        self._ensure_streams()
        out = []
        for cyc in self.open_cycles():
            if budget.exhausted(reserve=20):
                out.append(f"{cyc['cycle_id']}: deferred (run-time budget)")
                continue
            if cyc["next_retry_ms"] and self.now() < cyc["next_retry_ms"] and not force:
                out.append(f"{cyc['cycle_id']}: waiting for retry")
                continue
            for _ in range(len(C.STAGES)):
                cyc = self.db.execute("SELECT * FROM rehabilitation_cycles WHERE cycle_id=?", (cyc["cycle_id"],)).fetchone()
                if cyc["stage"] == "CLOSED":
                    break
                r = self._step(cyc, heavy_ok, force)
                out.append(f"{cyc['cycle_id']}/{cyc['stage']}: {r}")
                if r != "advanced" or budget.exhausted(reserve=20):
                    break
        return out or "no open cycles"

    def _stage_row(self, cid, stage, status, result=None, failure=None, started=None, inputs=None):
        now = self.now()
        self.db.execute("""INSERT INTO cycle_stages(cycle_id,stage,status,started_ms,completed_ms,inputs,result,failure_reason,protocol,software)
            VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(cycle_id,stage) DO UPDATE SET status=excluded.status,
            completed_ms=excluded.completed_ms,result=COALESCE(excluded.result,result),failure_reason=excluded.failure_reason,
            inputs=COALESCE(excluded.inputs,inputs)""",
                        (cid, stage, status, started or now, now if status in ("COMPLETED", "FAILED") else None,
                         C.dump(inputs) if inputs is not None else None, C.dump(result) if result is not None else None, failure,
                         self.proto["version"], C.SOFTWARE_VERSION))

    def _cycle_set(self, cid, **kw):
        sets = ",".join(f"{k}=?" for k in kw)
        self.db.execute(f"UPDATE rehabilitation_cycles SET {sets} WHERE cycle_id=?", (*kw.values(), cid))

    def _mode(self, cid):
        row = self.db.execute("SELECT result FROM cycle_stages WHERE cycle_id=? AND stage='ELIGIBILITY_CHECK'", (cid,)).fetchone()
        return json.loads(row["result"]).get("evidence_mode", "FORWARD") if row and row["result"] else "FORWARD"

    def _evidence_stream(self, cyc, stream):
        if self._mode(cyc["cycle_id"]) != "HISTORICAL_REPLAY":
            return stream
        key = (stream.model_id, stream.version)
        if key not in self._replay:
            self._replay[key] = self.sources[stream.source].replay_stream(stream, self.proto["eligibility"]["replay_blocks"])
        return self._replay[key]

    def _step(self, cyc, heavy_ok, force):
        cid, stage, now = cyc["cycle_id"], cyc["stage"], self.now()
        stream = self.streams.get(cyc["model_id"])
        shadow_like = stage in ("SHADOW_TEST", "INDEPENDENT_COMPARISON")
        if stream is None and not shadow_like:
            return self._defer(cid, stage, "source unavailable")
        if stage in ("FAILURE_DIAGNOSIS", "HISTORICAL_BACKTEST", "WALK_FORWARD") and not heavy_ok:
            return self._defer(cid, stage, "resource pressure: heavy stage deferred")
        handler = {"FAILURE_DIAGNOSIS": self._diagnose, "IMPROVEMENT_HYPOTHESIS": self._hypotheses,
                   "CANDIDATE_GENERATION": self._generate, "HISTORICAL_BACKTEST": self._historical, "WALK_FORWARD": self._walk_forward,
                   "SHADOW_TEST": self._shadow_stage, "INDEPENDENT_COMPARISON": self._comparison,
                   "PROMOTION_OR_REJECTION": self._promotion, "KNOWLEDGE_RETENTION": self._retention}.get(stage)
        if handler is None:
            return self._defer(cid, stage, "no handler")
        return handler(cyc, stream)

    def _defer(self, cid, stage, why):
        with D.transaction(self.db):
            self._stage_row(cid, stage, "DEFERRED", failure=why)
            self._cycle_set(cid, status="DEFERRED", failure_reason=why, next_retry_ms=self.now() + HOUR)
            D.audit(self.db, self.now(), "stage_deferred", cid, dict(stage=stage, reason=why))
        return f"deferred: {why}"

    def _advance_to(self, cid, stage, result=None, done_stage=None):
        self._stage_row(cid, done_stage, "COMPLETED", result=result)
        self._cycle_set(cid, stage=stage, status="PENDING", failure_reason=None, next_retry_ms=None)

    def _close(self, cid, outcome, reason, stream=None, labeled_total=None):
        now = self.now()
        cls = failmod.classify_outcome(outcome)
        if cls in (failmod.NO_ALLOWED, failmod.NO_NEW_INFO, failmod.INSUFFICIENT) and stream is not None and outcome != C.V_SUCCESS:
            regmod.open_pause(self.db, now, stream.model_id, stream.version, cls, reason, labeled_total if labeled_total is not None else len(stream.labeled))
        self._cycle_set(cid, stage="CLOSED", status="COMPLETED", completed_ms=now, outcome=outcome, failure_reason=reason)
        D.audit(self.db, now, "cycle_closed", cid, dict(outcome=outcome, reason=reason))

    def _active(self, cid):
        return self.db.execute("SELECT * FROM candidates WHERE cycle_id=? AND verdict NOT IN (%s)" % ",".join("?" * len(TERMINAL)),
                               (cid, *sorted(TERMINAL))).fetchall()

    # --- stage: failure diagnosis -----------------------------------------------------------------------------------------
    def _diagnose(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        ev = self._evidence_stream(cyc, stream)
        ev.refit_supported = stream.refit_supported = self._refit_status(stream)
        found = diagnose_mod.diagnose(ev, self.proto, now)
        lab = [o.slot for o in ev.labeled]
        with D.transaction(self.db):
            self._stage_row(cid, "FAILURE_DIAGNOSIS", "RUNNING", inputs=dict(model=stream.model_id, version=stream.version,
                                                                              evidence_mode=self._mode(cid), n=len(lab)))
            for d in found:
                self.db.execute("INSERT OR IGNORE INTO diagnoses VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (d["diagnosis_id"], stream.model_id, stream.version, None, d["code"], d["evidence_status"],
                                 d["claim_type"], d["affected_regime"], d["sample_size"], C.dump(d["measured"]),
                                 C.dump(d["interventions"]), now, "AUTONOMOUS"))
            if lab:
                splits.record_exposure(self.db, now, stream.model_id, lab[0], lab[-1], "diagnosis", cid)
            self._task("diagnose", "OK", dict(model=stream.model_id, found=len(found)))
            if not found:
                self._stage_row(cid, "FAILURE_DIAGNOSIS", "COMPLETED", result=dict(found=0, mode=self._mode(cid)))
                self._close(cid, "NO_SUPPORTED_DIAGNOSIS", "no evidence-supported weakness could be identified from the available observations", stream=stream,
                            labeled_total=len(ev.labeled))
                return "closed: no supported diagnosis"
            self._advance_to(cid, "IMPROVEMENT_HYPOTHESIS", dict(found=len(found), codes=[d["code"] for d in found]), "FAILURE_DIAGNOSIS")
        return "advanced"

    # --- stage: hypotheses + candidate plan --------------------------------------------------------------------------------
    def _diagnoses(self, stream):
        rows = self.db.execute("SELECT * FROM diagnoses WHERE model_id=? AND version=?", (stream.model_id, stream.version)).fetchall()
        out = [dict(diagnosis_id=r["diagnosis_id"], code=r["code"], evidence_status=r["evidence_status"], affected_regime=r["affected_regime"],
                    sample_size=r["sample_size"], measured=json.loads(r["measured"]), interventions=json.loads(r["interventions"])) for r in rows]
        sup = [d for d in out if d["evidence_status"] == "SUPPORTED"]
        return sup or out

    def _hypotheses(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        ev = self._evidence_stream(cyc, stream)
        ev.refit_supported = stream.refit_supported
        diags = self._diagnoses(stream)
        if FB.enabled(self.paths):
            with D.transaction(self.db):
                diags = FB.prioritise(self.db, now, cid, stream.model_id, diags)
        created_today = self.db.execute("SELECT count(*) FROM candidates WHERE created_ms>?", (now - C.DAY,)).fetchone()[0]
        existing = {r[0] for r in self.db.execute("SELECT config_hash FROM candidates WHERE model_id=? AND parent_version=?",
                                                  (stream.model_id, stream.version))}
        # An identical configuration on this parent is a pure duplicate while it is running and after it has already succeeded. Failed or
        # inconclusive attempts are not blocked here: the research memory decides whether the evidence has changed enough to retest them.
        settled = set(TERMINAL) - {C.V_SUCCESS}
        active = {r[0] for r in self.db.execute("SELECT config_hash FROM candidates WHERE model_id=? AND parent_version=? AND verdict NOT IN (%s)"
                                                % ",".join("?" * len(settled)), (stream.model_id, stream.version, *sorted(settled)))}
        chosen, note, blocked = generator.plan(self.db, ev, diags, self.proto, now, now, created_today, existing, active_hashes=active,
                                               labeled_total=len(ev.labeled), followups=self._followups(stream, diags))
        with D.transaction(self.db):
            self._stage_row(cid, "IMPROVEMENT_HYPOTHESIS", "RUNNING")
            for b in blocked:
                D.audit(self.db, now, "memory_blocked_intervention", cid, b)
            if FB.enabled(self.paths):
                FB.record_outcome(self.db, now, cid, stream.model_id, [o["diagnosis"]["code"] for o in chosen], note)
            if not chosen:
                self._stage_row(cid, "IMPROVEMENT_HYPOTHESIS", "COMPLETED", result=dict(planned=0, note=note))
                outcome = "NO_NEW_INFORMATION" if note.startswith("no new information") else "NO_ALLOWED_INTERVENTION"
                self._close(cid, outcome, note, stream=stream, labeled_total=len(ev.labeled))
                return "closed: " + note
            plan = []
            for opt in chosen:
                spec = opt["spec"]
                h = hypotheses.build(stream, opt["diagnosis"], spec["strategy"], spec["params"], self.proto, now)
                self.db.execute("INSERT OR IGNORE INTO improvement_hypotheses VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (h["hypothesis_id"], h["model_id"], h["version"], h["diagnosis_id"], h["weakness"], C.dump(h["modification"]),
                                 h["expected"], h["primary_metric"], C.dump(h["secondary_metrics"]), C.dump(h["invalidation"]),
                                 h["required_n"], h["protocol"], h["max_attempts"], h["criteria_digest"], now, h["provenance"], h["status"]))
                plan.append(dict(spec=spec, hash=opt["hash"], diagnosis_id=opt["diagnosis"]["diagnosis_id"], code=opt["diagnosis"]["code"],
                                 regime=opt["diagnosis"].get("affected_regime"), hypothesis_id=h["hypothesis_id"], memory=opt["memory"],
                                 origin=opt.get("origin", "CATALOGUE"), follow=opt.get("follow"), labeled_total=len(ev.labeled),
                                 last_slot=ev.labeled[-1].slot if ev.labeled else None))
            self._advance_to(cid, "CANDIDATE_GENERATION", dict(planned=len(plan), plan=plan), "IMPROVEMENT_HYPOTHESIS")
        return "advanced"

    def _followups(self, stream, diags):
        """Evidence-justified follow-up candidates from this parent's recorded failures: bounded depth, bounded count, never acted on twice."""
        fu = self.policy["followup"]
        out, used = [], {r[0] for r in self.db.execute("SELECT follows_candidate_id FROM followup_links")}
        rows = self.db.execute("""SELECT f.analysis_id,f.candidate_id,f.recommended,f.failure_class FROM failure_analyses f
                                  WHERE f.model_id=? AND f.parent_version=? AND f.failure_class=? ORDER BY f.created_ms""",
                               (stream.model_id, stream.version, failmod.SCIENTIFIC)).fetchall()
        for r in rows:
            if r["candidate_id"] in used:
                continue
            depth = 1 + (self.db.execute("SELECT depth FROM followup_links WHERE candidate_id=?", (r["candidate_id"],)).fetchone() or [0])[0]
            if depth > fu["max_depth"]:
                continue
            cand = self.db.execute("SELECT hypothesis_id FROM candidates WHERE candidate_id=?", (r["candidate_id"],)).fetchone()
            hyp = self.db.execute("SELECT diagnosis_id FROM improvement_hypotheses WHERE hypothesis_id=?", (cand["hypothesis_id"],)).fetchone()
            for rec in json.loads(r["recommended"]):
                if rec["kind"] == "CANDIDATE" and len(out) < fu["max_followups_per_cycle"] and hyp and any(d["diagnosis_id"] == hyp["diagnosis_id"] for d in diags):
                    out.append(dict(spec=rec["spec"], mechanism=rec["mechanism"], distinguishes=rec.get("distinguishes"), analysis_id=r["analysis_id"],
                                    follows_candidate_id=r["candidate_id"], diagnosis_id=hyp["diagnosis_id"], depth=depth))
        return out

    def _generate(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        row = self.db.execute("SELECT result FROM cycle_stages WHERE cycle_id=? AND stage='IMPROVEMENT_HYPOTHESIS'", (cid,)).fetchone()
        plan = json.loads(row["result"])["plan"]
        cutoff = now
        with D.transaction(self.db):
            self._stage_row(cid, "CANDIDATE_GENERATION", "RUNNING")
            made = []
            for i, p in enumerate(plan):
                diag = next(d for d in self._diagnoses(stream) if d["diagnosis_id"] == p["diagnosis_id"])
                opt = dict(spec=p["spec"], hash=p["hash"], diagnosis=diag, memory=p["memory"])
                opt["origin"], opt["follow"] = p.get("origin", "CATALOGUE"), p.get("follow")
                c = generator.materialize(stream, opt, self.proto, now, cutoff, i + 1, len(plan), cid)
                cfg = C.dump(c["config"])
                prior = self.db.execute("SELECT count(*) FROM candidates WHERE model_id=? AND parent_version=? AND config_hash=?",
                                        (c["model_id"], c["parent_version"], c["config_hash"])).fetchone()[0]
                self.db.execute("INSERT OR IGNORE INTO candidates(candidate_id,cycle_id,hypothesis_id,model_id,parent_version,strategy,config,"
                                "config_hash,training_cutoff_ms,data_dependencies,software,seed,family_size,status,verdict,verdict_reason,"
                                "created_ms,provenance) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (c["candidate_id"], cid, p["hypothesis_id"], c["model_id"], c["parent_version"], c["strategy"], cfg,
                                 c["config_hash"], cutoff, C.dump(c["data_dependencies"]), c["software"], c["seed"], c["family_size"],
                                 "GENERATED", C.V_INSUFFICIENT, "awaiting historical validation", now, "AUTONOMOUS"))
                self.db.execute("INSERT OR IGNORE INTO candidate_lineage VALUES(?,?,?,?)",
                                (c["candidate_id"], f"{stream.model_id}@v{stream.version}", "MODEL_VERSION", i + 1))
                regmod.register(self.db, now, candidate_id=c["candidate_id"], model_id=c["model_id"], parent_version=c["parent_version"],
                                config_hash=c["config_hash"], weakness_code=p["code"], strategy=c["strategy"], regime_key=ctxmod.key(ctxmod.from_diagnosis(diag, None)),
                                labeled_total=p.get("labeled_total"), last_slot=p.get("last_slot"), training_cutoff_ms=cutoff,
                                origin=p.get("origin", "CATALOGUE"), epoch=prior)
                if p.get("follow"):
                    fo = p["follow"]
                    self.db.execute("INSERT OR IGNORE INTO followup_links VALUES(?,?,?,?,?,?)",
                                    (c["candidate_id"], fo["follows_candidate_id"], fo["analysis_id"], fo["mechanism"], fo["depth"], now))
                    D.audit(self.db, now, "followup_generated", c["candidate_id"], dict(of=fo["follows_candidate_id"], mechanism=fo["mechanism"]))
                self._artifact(c["candidate_id"], "config", c["config"], now)
                if p["memory"].get("reconsidered"):
                    memory.mark_reconsidered(self.db, now, stream.family, p["code"], p["spec"]["strategy"], p["memory"]["reconsidered"])
                made.append(c["candidate_id"])
                D.audit(self.db, now, "candidate_generated", c["candidate_id"], dict(strategy=c["strategy"], parent=stream.model_id))
            self._task("generate", "OK", dict(model=stream.model_id, candidates=len(made)))
            self._advance_to(cid, "HISTORICAL_BACKTEST", dict(candidates=made), "CANDIDATE_GENERATION")
        return "advanced"

    def _artifact(self, candidate_id, kind, body, now):
        raw = C.dump(body)
        self.db.execute("INSERT OR IGNORE INTO candidate_artifacts VALUES(?,?,?,?,?)", (candidate_id, kind, raw, C.sha(raw.encode()), now))

    def _load_artifact(self, candidate_id, kind):
        r = self.db.execute("SELECT body,sha256 FROM candidate_artifacts WHERE candidate_id=? AND kind=?", (candidate_id, kind)).fetchone()
        if r is None:
            return None
        if C.sha(r["body"].encode()) != r["sha256"]:
            raise ValueError(f"artifact {kind} of {candidate_id} failed its integrity fingerprint")
        return json.loads(r["body"])

    def _memory_context(self, c):
        """Structured, immutable market context and evidence identity for one candidate, from rows written before the candidate existed."""
        hyp = self.db.execute("SELECT * FROM improvement_hypotheses WHERE hypothesis_id=?", (c["hypothesis_id"],)).fetchone()
        d = self.db.execute("SELECT * FROM diagnoses WHERE diagnosis_id=?", (hyp["diagnosis_id"],)).fetchone() if hyp else None
        diag = dict(d, measured=json.loads(d["measured"])) if d else {}
        ctx = ctxmod.from_diagnosis(diag, None) if diag else dict(scope=ctxmod.MARKET_WIDE, regime_at_decision=ctxmod.MARKET_WIDE)
        reg = self.db.execute("SELECT labeled_total,evidence_digest FROM experiment_registry WHERE candidate_id=?", (c["candidate_id"],)).fetchone()
        return dict(context=ctx, config_hash=c["config_hash"], labeled_total=reg["labeled_total"] if reg else None,
                    evidence_digest=reg["evidence_digest"] if reg else None, legacy_regime=(diag or {}).get("affected_regime")), hyp, diag

    def _candidate_end(self, c, verdict, status, reason, stage, numbers=None, weakness=None, regime=None):
        """Terminate a candidate, record its rejection reason and retain what was learned."""
        now = self.now()
        self.db.execute("UPDATE candidates SET verdict=?,status=?,verdict_reason=? WHERE candidate_id=?",
                        (verdict, status, reason, c["candidate_id"]))
        self.db.execute("INSERT OR IGNORE INTO rejection_reasons VALUES(?,?,?,?,?)", (c["candidate_id"], stage, verdict, reason, now))
        h = self.db.execute("SELECT weakness FROM improvement_hypotheses WHERE hypothesis_id=?", (c["hypothesis_id"],)).fetchone()
        m = self.db.execute("SELECT family,asset FROM models WHERE model_id=?", (c["model_id"],)).fetchone()
        code = (weakness or h["weakness"].split(":")[0])
        mc, hyp_row, _ = self._memory_context(c)
        memory.record(self.db, now, candidate_id=c["candidate_id"], model_id=c["model_id"], family=m["family"], asset=m["asset"],
                      weakness=code, intervention=c["strategy"], regime=regime or mc["legacy_regime"], outcome=verdict,
                      evidence_n=(numbers or {}).get("n", 0), numbers=dict(numbers or {}, failed_stage=stage),
                      config_hash=mc["config_hash"], labeled_total=mc["labeled_total"], context=mc["context"], evidence_digest=mc["evidence_digest"])
        refit = bool((self.streams.get(c["model_id"]) or object()).__dict__.get("refit_supported", False)) if self.streams.get(c["model_id"]) else False
        depth = (self.db.execute("SELECT depth FROM followup_links WHERE candidate_id=?", (c["candidate_id"],)).fetchone() or [0])[0]
        if stage in failmod.KIND:
            failmod.analyze(self.db, now, candidate=c, verdict=verdict, stage=stage, reason=reason, hypothesis=dict(hyp_row) if hyp_row else None,
                            proto=self.proto, policy=self.policy, labeled_total=mc["labeled_total"], context=mc["context"], refit_supported=refit,
                            followup_depth=depth)
        D.audit(self.db, now, "candidate_ended", c["candidate_id"], dict(verdict=verdict, stage=stage, reason=reason))

    # --- stage: historical backtest ----------------------------------------------------------------------------------------
    def _historical(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        ev = self._evidence_stream(cyc, stream)
        todo = [c for c in self._active(cid) if not self.db.execute(
            "SELECT 1 FROM historical_backtests WHERE candidate_id=? AND period='screen'", (c["candidate_id"],)).fetchone()]
        waiting = 0
        for c in todo:
            spec = json.loads(c["config"])
            seed = c["seed"]
            try:
                if library.is_refit(spec):
                    res = historical.screen_refit(self.db, ev, spec, self.sources[stream.source], self.proto, cid, now, seed,
                                                  max((o.slot for o in stream.opps), default=0) + 4 if stream.opps else 10 ** 9)
                else:
                    res = historical.screen_posthoc(self.db, ev, spec, self.proto, cid, now, seed)
            except Exception as err:
                res = dict(status="ERROR", passed=None, reasons=[f"{type(err).__name__}: {err}"])
            with D.transaction(self.db):
                if res["status"] in ("INSUFFICIENT_DATA", "ERROR"):
                    waiting += 1
                    D.audit(self.db, now, "historical_deferred", c["candidate_id"], res["reasons"])
                    continue
                fitted = res.pop("final_fitted", None)
                self.db.execute("INSERT INTO historical_backtests VALUES(?,?,?,?,?,?,?)",
                                (c["candidate_id"], "screen", sum(p.get("n", 0) for p in res.get("periods", {}).values()),
                                 C.dump(res), int(bool(res["passed"])), self.proto["version"], now))
                if res["passed"]:
                    self._artifact(c["candidate_id"], "fitted", dict(fitted=fitted, key=stream.key), now)
                else:
                    sel = (res.get("periods") or {}).get("selection") or (res.get("periods") or {}).get("development") or {}
                    self._candidate_end(c, C.V_HIST_FAILED, "REJECTED", "; ".join(res["reasons"]), "HISTORICAL_BACKTEST",
                                        dict(n=sel.get("n", 0), gain=sel.get("gain"), interval=sel.get("interval")))
        if waiting:
            with D.transaction(self.db):
                self._stage_row(cid, "HISTORICAL_BACKTEST", "WAITING", failure=f"{waiting} candidate(s) lack sufficient historical data")
                self._cycle_set(cid, status="WAITING", next_retry_ms=now + 6 * HOUR)
            return "waiting for historical data"
        return self._maybe_advance(cid, "WALK_FORWARD", "HISTORICAL_BACKTEST")

    def _maybe_advance(self, cid, nxt, done):
        with D.transaction(self.db):
            active = self._active(cid)
            if not active:
                self._stage_row(cid, done, "COMPLETED", result=dict(survivors=0))
                self._cycle_set(cid, stage="PROMOTION_OR_REJECTION", status="PENDING")
                return "advanced"
            self._advance_to(cid, nxt, dict(survivors=[c["candidate_id"] for c in active]), done)
        return "advanced"

    # --- stage: walk-forward -------------------------------------------------------------------------------------------------
    def _walk_forward(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        ev = self._evidence_stream(cyc, stream)
        for c in self._active(cid):
            if self.db.execute("SELECT 1 FROM walk_forward_results WHERE candidate_id=? AND fold=-1", (c["candidate_id"],)).fetchone():
                continue
            spec = json.loads(c["config"])
            try:
                if library.is_refit(spec):
                    samples = self.sources[stream.source].samples(stream.asset, max((o.slot for o in stream.opps), default=0) + 4
                                                                  if stream.opps else 10 ** 9)
                    folds, _, why = wf.refit_folds(spec, stream.key, samples, self.proto, stream.opps[0].slot if stream.opps else 10 ** 9)
                else:
                    from diagnostics.regimes import tag
                    folds, why = wf.posthoc_folds(spec, tag(ev.labeled, asset=stream.asset), self.proto)
                verdict = wf.judge(folds, self.proto, c["seed"]) if folds else dict(passed=None, reasons=[why])
            except Exception as err:
                verdict = dict(passed=None, reasons=[f"{type(err).__name__}: {err}"])
            with D.transaction(self.db):
                if verdict["passed"] is None:
                    D.audit(self.db, now, "walk_forward_deferred", c["candidate_id"], verdict["reasons"])
                    self._stage_row(cid, "WALK_FORWARD", "WAITING", failure="; ".join(verdict["reasons"]))
                    self._cycle_set(cid, status="WAITING", next_retry_ms=now + 6 * HOUR)
                    return "waiting for walk-forward data"
                for f in verdict["folds"]:
                    self.db.execute("INSERT OR IGNORE INTO walk_forward_results VALUES(?,?,?,?,?)",
                                    (c["candidate_id"], f["fold"], C.dump(f), self.proto["version"], now))
                self.db.execute("INSERT OR IGNORE INTO walk_forward_results VALUES(?,?,?,?,?)",
                                (c["candidate_id"], -1, C.dump(dict(passed=verdict["passed"], reasons=verdict["reasons"],
                                                                    positive_fold_fraction=verdict["positive_fold_fraction"],
                                                                    pooled=verdict["pooled"])), self.proto["version"], now))
                if not verdict["passed"]:
                    p = verdict["pooled"]
                    self._candidate_end(c, C.V_WF_FAILED, "REJECTED", "; ".join(verdict["reasons"]), "WALK_FORWARD",
                                        dict(n=p["n"], gain=p["gain"], interval=p["interval"]))
        return self._maybe_advance(cid, "SHADOW_TEST", "WALK_FORWARD")

    # --- stage: prospective shadow ---------------------------------------------------------------------------------------------
    def _shadow_stage(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        cands = self._active(cid)
        if not cands:
            with D.transaction(self.db):
                self._advance_to(cid, "PROMOTION_OR_REJECTION", dict(note="no candidate in shadow"), "SHADOW_TEST")
            return "advanced"
        with D.transaction(self.db):
            for c in cands:
                if c["shadow_start_ms"] is None:
                    self.db.execute("UPDATE candidates SET shadow_start_ms=?,status='SHADOW',verdict=?,verdict_reason=? WHERE candidate_id=?",
                                    (now, C.V_SHADOW, "prospective shadow testing started", c["candidate_id"]))
                    m = self.db.execute("SELECT family,asset FROM models WHERE model_id=?", (c["model_id"],)).fetchone()
                    h = self.db.execute("SELECT weakness FROM improvement_hypotheses WHERE hypothesis_id=?", (c["hypothesis_id"],)).fetchone()
                    mc, _, _ = self._memory_context(c)
                    memory.record(self.db, now, candidate_id=c["candidate_id"], model_id=c["model_id"], family=m["family"], asset=m["asset"],
                                  weakness=h["weakness"].split(":")[0], intervention=c["strategy"], regime=mc["legacy_regime"], outcome=C.V_SHADOW,
                                  evidence_n=0, numbers={}, config_hash=mc["config_hash"], labeled_total=mc["labeled_total"], context=mc["context"],
                                  evidence_digest=mc["evidence_digest"])
            self._stage_row(cid, "SHADOW_TEST", "WAITING", result=dict(candidates=[c["candidate_id"] for c in cands]))
            self._cycle_set(cid, status="WAITING")
        due = []
        for c in self.db.execute("SELECT * FROM candidates WHERE cycle_id=? AND status='SHADOW'", (cid,)):
            p = shadow_mod.progress(self.db, c["candidate_id"], c["shadow_start_ms"], self.proto, now)
            due.append(p["window_elapsed"])
        if all(due):
            with D.transaction(self.db):
                self._advance_to(cid, "INDEPENDENT_COMPARISON", None, "SHADOW_TEST")
            return "advanced"
        return "waiting for the fixed review window"

    def shadow_tasks(self, force=False):
        """Register new prospective predictions (every 5 minutes) and settle outcomes (every 15) for candidates in shadow."""
        do_settle = self._due("settle", force)
        if not self._due("shadow", force) and not do_settle:
            return "not due"
        self._ensure_streams()
        now = self.now()
        out = []
        for c in self.db.execute("SELECT * FROM candidates WHERE status='SHADOW'").fetchall():
            stream = self.streams.get(c["model_id"])
            if stream is None:
                out.append(f"{c['candidate_id']}: source unavailable, opportunities may be missed")
                continue
            try:
                fitted = (self._load_artifact(c["candidate_id"], "fitted") or {}).get("fitted")
            except ValueError as err:
                with D.transaction(self.db):
                    D.incident(self.db, now, "candidate_artifact_corrupt", c["candidate_id"], str(err))
                    self._candidate_end(c, C.V_INTEGRITY, "REJECTED", str(err), "SHADOW_TEST")
                continue
            if fitted is None:
                continue
            with D.transaction(self.db):
                reg = shadow_mod.register(self.db, now, c, stream, fitted)
                st = shadow_mod.settle(self.db, now, c, stream) if do_settle else {}
            out.append(f"{c['candidate_id']}: {reg} {st}")
        with D.transaction(self.db):
            self._task("shadow", "OK", dict(candidates=len(out)))
            if do_settle:
                self._task("settle", "OK")
        return out or "no candidates in shadow"

    # --- stage: independent comparison -------------------------------------------------------------------------------------------
    def _incidents_for(self, candidate_id):
        return [f"{r['kind']}: {r['detail']}" for r in self.db.execute(
            "SELECT kind,detail FROM incidents WHERE ref=? AND resolved_ms IS NULL", (candidate_id,))]

    def _comparison(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        results = []
        for c in self.db.execute("SELECT * FROM candidates WHERE cycle_id=? AND status='SHADOW'", (cid,)).fetchall():
            if self.db.execute("SELECT 1 FROM statistical_reviews WHERE candidate_id=?", (c["candidate_id"],)).fetchone():
                continue
            start = shadow_mod.window_start(c["shadow_start_ms"])
            rows = shadow_mod.rows(self.db, c["candidate_id"])
            r = review_mod.review(rows, start, now, self.proto, family_size=c["family_size"],
                                  incidents=self._incidents_for(c["candidate_id"]), seed=c["seed"])
            if r["verdict"] == C.V_SHADOW:
                continue
            with D.transaction(self.db):
                rid = "REV-" + digest([c["candidate_id"], start])[:12]
                self.db.execute("INSERT OR IGNORE INTO statistical_reviews VALUES(?,?,?,?,?,?,?,?)",
                                (rid, c["candidate_id"], self.proto["version"], start, r["window_end_ms"], C.dump(r), r["verdict"], now))
                inwin = [x for x in rows if start <= x["target_open_ms"] < r["window_end_ms"]]
                self.db.execute("INSERT OR IGNORE INTO paired_evaluations VALUES(?,?,?,?)",
                                (c["candidate_id"], "parent", rid, C.dump(r.get("summary", {}))))
                base_rows = [dict(x, p_parent=x["p_base"]) for x in inwin]
                self.db.execute("INSERT OR IGNORE INTO paired_evaluations VALUES(?,?,?,?)",
                                (c["candidate_id"], "training_frequency_baseline", rid,
                                 C.dump(pairs.summarize(base_rows, self.proto, c["seed"] + ":base", block_n=40, resamples=300))))
                numbers = dict(n=(r.get("summary") or {}).get("n", 0), gain=(r.get("summary") or {}).get("gain"),
                               interval=r.get("interval"))
                if r["verdict"] == C.V_IMPROVED:
                    self.db.execute("UPDATE candidates SET verdict=?,status='ACCEPTED',verdict_reason=? WHERE candidate_id=?",
                                    (C.V_SUCCESS, "; ".join(r["reasons"]), c["candidate_id"]))
                    self._record_memory(c, C.V_SUCCESS, numbers)
                elif r["verdict"] == C.V_DEGRADED:
                    self._candidate_end(c, C.V_REJECTED, "REJECTED", "; ".join(r["reasons"]), "INDEPENDENT_COMPARISON", numbers)
                else:
                    self._candidate_end(c, r["verdict"], "CLOSED", "; ".join(r["reasons"]), "INDEPENDENT_COMPARISON", numbers)
            results.append((c["candidate_id"], r["verdict"]))
        with D.transaction(self.db):
            if not self.db.execute("SELECT 1 FROM candidates WHERE cycle_id=? AND status='SHADOW'", (cid,)).fetchone():
                self._advance_to(cid, "PROMOTION_OR_REJECTION", dict(reviews=results), "INDEPENDENT_COMPARISON")
                return "advanced"
        return "waiting"

    def _record_memory(self, c, outcome, numbers):
        m = self.db.execute("SELECT family,asset FROM models WHERE model_id=?", (c["model_id"],)).fetchone()
        h = self.db.execute("SELECT weakness FROM improvement_hypotheses WHERE hypothesis_id=?", (c["hypothesis_id"],)).fetchone()
        mc, _, _ = self._memory_context(c)
        memory.record(self.db, self.now(), candidate_id=c["candidate_id"], model_id=c["model_id"], family=m["family"], asset=m["asset"],
                      weakness=h["weakness"].split(":")[0], intervention=c["strategy"], regime=mc["legacy_regime"], outcome=outcome,
                      evidence_n=numbers.get("n", 0), numbers=numbers, config_hash=mc["config_hash"], labeled_total=mc["labeled_total"],
                      context=mc["context"], evidence_digest=mc["evidence_digest"])

    def reviews(self, force=False):
        if not self._due("review", force):
            return "not due"
        out = []
        for cyc in self.db.execute("SELECT * FROM rehabilitation_cycles WHERE stage IN ('SHADOW_TEST','INDEPENDENT_COMPARISON')").fetchall():
            out.append(self._step(cyc, True, force) if cyc["stage"] != "SHADOW_TEST" else self._step(cyc, True, force))
        with D.transaction(self.db):
            self._task("review", "OK", dict(checked=len(out)))
        return out or "no cycles in shadow"

    # --- stages: promotion, retention -----------------------------------------------------------------------------------------------
    def _promotion(self, cyc, stream):
        cid, now = cyc["cycle_id"], self.now()
        with D.transaction(self.db):
            for c in self.db.execute("SELECT * FROM candidates WHERE cycle_id=?", (cid,)).fetchall():
                if c["verdict"] == C.V_SUCCESS:
                    rev = self.db.execute("SELECT review_id FROM statistical_reviews WHERE candidate_id=?", (c["candidate_id"],)).fetchone()
                    ref = rev["review_id"] if rev else None
                    self.db.execute("INSERT OR IGNORE INTO promotion_decisions(candidate_id,level,decision,reason,evidence_ref,decided_ms) "
                                    "VALUES(?,?,?,?,?,?)", (c["candidate_id"], 1, "ACCEPTED_TO_RESEARCH_REGISTRY",
                                                            "passed the frozen independent prospective review", ref, now))
                    self.db.execute("INSERT OR IGNORE INTO promotion_decisions(candidate_id,level,decision,reason,evidence_ref,decided_ms) "
                                    "VALUES(?,?,?,?,?,?)", (c["candidate_id"], 2, "INTEGRATION_ELIGIBLE",
                                                            "machine-readable evidence available for a separately approved integration protocol", ref, now))
                    self.db.execute("INSERT OR IGNORE INTO promotion_decisions(candidate_id,level,decision,reason,evidence_ref,decided_ms) "
                                    "VALUES(?,?,?,?,?,?)", (c["candidate_id"], 3, "NOT_ENABLED",
                                                            "production activation is disabled by protocol; requires separate approved deployment", ref, now))
            self._advance_to(cid, "KNOWLEDGE_RETENTION", None, "PROMOTION_OR_REJECTION")
        return "advanced"

    def _retention(self, cyc, stream):
        cid = cyc["cycle_id"]
        with D.transaction(self.db):
            verdicts = [r["verdict"] for r in self.db.execute("SELECT verdict FROM candidates WHERE cycle_id=?", (cid,))]
            outcome = C.V_SUCCESS if C.V_SUCCESS in verdicts else (verdicts[0] if len(set(verdicts)) == 1 else "NO_CONFIRMED_IMPROVEMENT")
            self._stage_row(cid, "KNOWLEDGE_RETENTION", "COMPLETED", result=dict(verdicts=verdicts))
            self._close(cid, outcome if verdicts else "NO_CANDIDATES", "all candidates reached a terminal verdict")
        return "advanced"


# ------------------------------------------------------------------------------------------------ CLI
def build_sources(paths):
    from source_adapters.analytical import AnalyticalSource
    from source_adapters.ml import MlSource
    return {"ml": MlSource(paths), "analytical": AnalyticalSource(paths)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="JEV Autonomous Model Rehabilitation Engine (one bounded execution)")
    ap.add_argument("--root", default=str(Path.home() / "rehabilitation-lab"))
    ap.add_argument("--home", default=None)
    ap.add_argument("--mode", default="cycle", choices=["cycle", "monitor", "assess", "advance", "shadow", "review", "export", "status"])
    ap.add_argument("--force", action="store_true", help="ignore task intervals (manual runs are recorded as such)")
    ap.add_argument("--trigger", default="manual", choices=["timer", "manual", "boot"],
                    help="who started this run; the scheduler passes 'timer' so genuine scheduled execution can be verified")
    args = ap.parse_args(argv)
    paths = C.Paths(args.root, args.home)
    paths.ensure()
    lock = resources.Lock(paths.locks / "engine.lock")
    if not lock.acquire():
        print("another instance is running; exiting", file=sys.stderr)
        return 0
    try:
        eng = Engine(paths, build_sources(paths))
        if args.force:
            with D.transaction(eng.db):
                eng.db.execute("INSERT INTO manual_actions(at_ms,ref,detail,provenance) VALUES(?,?,?,?)",
                               (eng.now(), args.mode, "forced run from the command line", "MANUAL"))
        if args.mode == "status":
            print(json.dumps(dict(schema=D.schema_version(eng.db), protocol=eng.proto["version"], models=eng.db.execute("select count(*) from models").fetchone()[0])))
            return 0
        res = eng.run(args.mode, args.force, args.trigger)
        print(json.dumps(res, default=str)[:4000])
        return 0 if res["status"] == "COMPLETED" else 1
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main())
