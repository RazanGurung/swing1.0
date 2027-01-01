"""The controller. One tick: intake -> evidence screening -> candidate lifecycle sync -> promotion gate -> (permitted) authorisation request -> receipt verification -> monitoring -> safety/performance
rollback requests -> failure analysis -> verdicts -> publication. Every step is idempotent, append-only and bounded; a crash between any two steps is repaired by the next tick because each
decision is keyed by its cause. Fusion's own lifecycle remains the single path that changes a champion; this controller can only ask it, through requests Fusion validates."""
import json
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from . import bundles as BUN
from . import db as DB
from . import evidence as EVD
from . import failure as FAIL
from . import fusionview as FV
from . import gate as GATE
from . import intake as IN
from . import lifecycle as LC
from . import publish as PUB
from . import routing
from . import verdict as VER
from .config import HOUR_MS, MAX_LEVERAGE, SOFTWARE_VERSION, Paths, digest, dump, load_protocol, sha

TRACK_A_END_MS = int(datetime(2026, 12, 31, 17, 24, tzinfo=timezone.utc).timestamp() * 1000)
AUTOMATIC = ("AUTOMATIC_PAPER_CANARY", "AUTOMATIC_PAPER_PROMOTION")
ORIGIN_BY_PRODUCER = {"fusion": "AUTONOMOUS", "decision-evaluation": "AUTONOMOUS", "depth-evidence": "CODEX_OPERATIONAL", "historical-replay": "CLAUDE_IMPLEMENTED"}
PATHS = {
    "HISTORICAL_SCREEN": ["HISTORICAL_SCREENING"],
    "WALK_FORWARD": ["HISTORICAL_SCREENING", "WALK_FORWARD_TESTING"],
    "SHADOW": ["HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING"],
    "REJECTED_HISTORICAL": ["HISTORICAL_SCREENING", "HISTORICAL_REJECTED"],
    "REJECTED_REVIEW": ["HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "REVIEW_REJECTED"],
    "ELIGIBLE": ["HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE"],
    "ACTIVE": ["HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE", "PAPER_ACTIVE"],
    "ROLLED_BACK": ["HISTORICAL_SCREENING", "WALK_FORWARD_TESTING", "AWAITING_PROSPECTIVE_SHADOW", "PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE", "PAPER_ACTIVE", "ROLLED_BACK"],
}


class ProtocolChanged(Exception):
    pass


class Controller:
    def __init__(self, root, home=None, clock=None, protocol_file=None):
        self.paths = Paths(root, home)
        self.paths.ensure()
        self.clock = clock or (lambda: int(time.time() * 1000))
        self.proto, self.proto_sha = load_protocol(protocol_file)
        self.db = DB.migrate(DB.open_db(self.paths.db), self.now)
        self.freeze_protocol()

    @property
    def now(self):
        return int(self.clock())

    def freeze_protocol(self):
        row = self.db.execute("SELECT sha FROM pm_protocols WHERE name=?", (self.proto["protocol"],)).fetchone()
        if row is None:
            with DB.tx(self.db):
                self.db.execute("INSERT INTO pm_protocols VALUES(?,?,?,?)", (self.proto_sha, self.proto["protocol"], dump(self.proto), self.now))
        elif row[0] != self.proto_sha:
            self.protocol_ok = False
            raise ProtocolChanged(f"the frozen protocol {self.proto['protocol']} changed; a new version requires a new name")
        self.protocol_ok = True

    # ---- mode -------------------------------------------------------------------------------------------------------------------------------------
    def mode(self):
        m = DB.meta(self.db, "mode", "OBSERVE_ONLY")
        return m if m in self.proto["modes"] else "PAUSED"                       # an unreadable mode fails to the safest state

    def allows(self, what, mode=None):
        return bool(self.proto["mode_permissions"][mode or self.mode()][what])

    def set_mode(self, mode, actor, reason, track_a_verified=False, deployment_verified=False):
        """Only a human-run command changes the mode. Automatic modes also need: the Track A window finished, an explicit Track A verification and an explicit deployment verification."""
        if mode not in self.proto["modes"]:
            raise ValueError(f"unknown mode {mode}")
        if mode in AUTOMATIC:
            if self.now < TRACK_A_END_MS:
                raise PermissionError("Track A is still inside its protected observation window; automatic paper modes cannot be enabled yet")
            if not (track_a_verified and deployment_verified):
                raise PermissionError("automatic modes need explicit Track A verification and explicit deployment verification; the date alone is not authorisation")
            if not FV.receiver_available(self.paths):
                raise PermissionError("Fusion's policy receiver is not present in its database; deploy the Fusion receiver migration first")
        with DB.tx(self.db):
            DB.set_meta(self.db, "mode", mode)
            self.db.execute("INSERT INTO pm_mode_log(at_ms,mode,actor,reason) VALUES(?,?,?,?)", (self.now, mode, actor, reason))
            self.db.execute("INSERT OR IGNORE INTO pm_interventions(at_ms,origin,description,ref) VALUES(?,?,?,?)", (self.now, "USER_DIRECTED", f"controller mode set to {mode}: {reason}", mode))
        return mode

    def record_intervention(self, origin, description, ref=None):
        if origin not in VER.ORIGINS:
            raise ValueError(f"origin must be one of {VER.ORIGINS}")
        with DB.tx(self.db):
            self.db.execute("INSERT OR IGNORE INTO pm_interventions(at_ms,origin,description,ref) VALUES(?,?,?,?)", (self.now, origin, description, ref))

    def check(self, subject, versus, verdict, body):
        """Append a monitoring/gate check only when it differs from the last one for this subject and verdict, so the log shows changes, not a heartbeat."""
        last = self.db.execute("SELECT body FROM pm_checks WHERE subject=? AND verdict=? ORDER BY check_id DESC LIMIT 1", (subject, verdict)).fetchone()
        if last and last[0] == dump(body):
            return
        self.db.execute("INSERT OR IGNORE INTO pm_checks(at_ms,subject,versus,verdict,body) VALUES(?,?,?,?,?)", (self.now, subject, versus, verdict, dump(body)))

    def incident(self, kind, ref, detail):
        self.db.execute("INSERT OR IGNORE INTO pm_incidents(at_ms,kind,ref,detail) VALUES(?,?,?,?)", (self.now, kind, ref, str(detail)[:400]))

    # ---- one tick ---------------------------------------------------------------------------------------------------------------------------------
    def tick(self):
        mode = self.mode()
        started = self.now
        run = started
        summary, error = {}, None
        try:
            if mode == "PAUSED":
                summary["paused"] = True
            else:
                summary = self._tick(mode)
        except Exception as e:                                                   # a failed tick is recorded and reported; it never half-applies because each step commits on its own
            error = f"{type(e).__name__}: {e}"
            self.incident("tick_failed", str(run), traceback.format_exc()[-300:])
        self.db.execute("INSERT INTO pm_runs(started_ms,finished_ms,mode,status,summary,error,software) VALUES(?,?,?,?,?,?,?)",
                        (started, self.now, mode, "FAILED" if error else "OK", dump(summary), error, SOFTWARE_VERSION))
        try:
            PUB.publish(self)
        except Exception as e:
            self.incident("publish_failed", str(run), f"{type(e).__name__}: {e}")
        return dict(mode=mode, error=error, **summary)

    def _tick(self, mode):
        out = {}
        if self.allows("intake", mode):
            findings, status = IN.gather(self.paths)
            with DB.tx(self.db):
                out["intake"] = IN.ingest(self.db, self.now, self.proto, findings)
                DB.set_meta(self.db, "producer_status", dump(status))
        out["integrity"] = self._integrity(mode)                                    # before anything is promoted: the evidence is questioned first
        try:
            fs = FV.state(self.paths)
        except FV.FusionUnavailable as e:
            self.incident("fusion_unreadable", "fusion.db", e)
            out["fusion"] = "UNAVAILABLE"
            return out
        with DB.tx(self.db):
            out["candidates"] = self.sync_candidates(fs, mode)
        reports = FV.reports(self.paths)
        with DB.tx(self.db):
            out["promotion"] = self.evaluate_promotions(fs, reports, mode)
        fs = FV.state(self.paths)
        with DB.tx(self.db):
            out["receipts"] = self.verify_receipts(fs)
            out["monitor"] = self.monitor(fs, reports, mode)
        fs = FV.state(self.paths)
        with DB.tx(self.db):
            self.sync_candidates(fs, mode)
            out["failures"] = FAIL.analyse(self, fs)
            out["verdicts"] = VER.compute(self, fs, reports)
        out["evolution"] = self._evolution(mode)
        return out

    def _integrity(self, mode):
        """Evidence integrity (promotionlab/evolution/integrity.py): reads other engines read-only, writes only this lab's append-only tables. A failure is an incident and never stops the tick."""
        try:
            from .evolution import integrity as INTEG
            return INTEG.run(self, mode)
        except Exception as e:
            self.incident("integrity_failed", str(self.now), f"{type(e).__name__}: {e}")
            return dict(error=f"{type(e).__name__}: {e}"[:200])

    def _evolution(self, mode):
        """Closed-loop follow-up of recorded failures (see promotionlab/evolution). It diagnoses in every mode that reads, and publishes a follow-up proposal only in modes that allow candidates.
        A failure here is recorded as an incident and never stops the controller's own work. `evolution_enabled` = 0 in pm_meta is the kill switch."""
        if DB.meta(self.db, "evolution_enabled", "1") != "1" or not self.allows("intake", mode):
            return dict(enabled=False)
        sync = None
        try:                                                                       # first learn every failure production has recorded (read-only), then investigate them
            from .evolution import sync as SYNC
            sync = SYNC.run(self, mode)
        except Exception as e:
            self.incident("failure_sync_failed", str(self.now), f"{type(e).__name__}: {e}")
            sync = dict(status="ERROR", error=f"{type(e).__name__}: {e}"[:200])
        try:
            from .evolution import followup as EVO
            out = EVO.run(self, mode)
        except Exception as e:
            self.incident("evolution_failed", str(self.now), f"{type(e).__name__}: {e}")
            out = dict(error=f"{type(e).__name__}: {e}"[:200])
        out["failure_sync"] = sync
        try:                                                                       # challengers screened against recorded decisions, so learning never waits for executed trades
            from .evolution import screen as SCR
            out["behavior_screen"] = SCR.run(self, mode)
        except Exception as e:
            self.incident("behavior_screen_failed", str(self.now), f"{type(e).__name__}: {e}")
            out["behavior_screen"] = dict(error=f"{type(e).__name__}: {e}"[:200])
        try:                                                                       # where every research question stands (derived, append-only; never edits another component's record)
            from .evolution import questions as QST
            out["questions"] = QST.run(self, mode)
        except Exception as e:
            self.incident("question_lifecycle_failed", str(self.now), f"{type(e).__name__}: {e}")
            out["questions"] = dict(error=f"{type(e).__name__}: {e}"[:200])
        try:                                                                       # the autonomous historical research cycle: off unless a human switched it on, bounded, never stops the controller
            from .evolution import autonomy as AUTO
            out["autonomy"] = AUTO.run(self, mode, **getattr(self, "autonomy_options", {}))
        except Exception as e:
            self.incident("autonomy_failed", str(self.now), f"{type(e).__name__}: {e}")
            out["autonomy"] = dict(error=f"{type(e).__name__}: {e}"[:200])
        try:                                                                       # receipts for what became of retained findings at their consumers (read-only upstream; off unless switched on)
            from .evolution import knowledge as KNW
            out["knowledge_receipts"] = KNW.sync_receipts(self, mode)
        except Exception as e:
            self.incident("knowledge_receipts_failed", str(self.now), f"{type(e).__name__}: {e}")
            out["knowledge_receipts"] = dict(error=f"{type(e).__name__}: {e}"[:200])
        return out

    # ---- candidate lifecycle ----------------------------------------------------------------------------------------------------------------------
    def walk(self, cid, path, reason, evidence=None, engine="fusion-lab"):
        have = {t["to_state"] for t in LC.history(self.db, cid)}
        done = 0
        for s in path:
            if s in have:
                continue
            if LC.transition(self.db, self.now, cid, s, engine, reason, f"sync:{s}", evidence, self.proto["protocol"]):
                done += 1
        return done

    def _bundle_for(self, fs, cand):
        """The immutable bundle for a candidate, created once. Returns None when the candidate is not a supported bounded parameter change."""
        pcid = "PC-" + cand["candidate_id"]
        existing = self.db.execute("SELECT body FROM pm_bundles WHERE candidate_id=? ORDER BY version DESC LIMIT 1", (pcid,)).fetchone()
        if existing:
            return json.loads(existing[0])
        pol = fs["policies"].get(cand["policy_id"])
        par = fs["policies"].get(cand["parent_policy"])
        if not pol or not par:
            return None
        n = self.db.execute("SELECT count(*) FROM pm_bundles").fetchone()[0]
        champ = self.db.execute("SELECT max(version) FROM pm_bundles b JOIN pm_transitions t ON t.candidate_id=b.candidate_id AND t.to_state='PAPER_ACTIVE'").fetchone()[0] or 0
        try:
            b = BUN.build(self.proto, pcid, cand["policy_id"], par["params"], pol["params"], version=n + 1, parent_version=champ or None, rollback_version=champ)
        except BUN.BundleError as e:
            self.incident("bundle_invalid", pcid, e)
            return None
        self.db.execute("INSERT INTO pm_bundles VALUES(?,?,?,?,?,?,?,?)", ("B-" + b["digest"][:16], b["digest"], b["policy_id"], b["version"], b["parent_version"], pcid, dump(b), self.now))
        return b

    def sync_candidates(self, fs, mode):
        made = moved = 0
        for fid, f in self._fusion_findings():
            ref = f["candidate_ref"]
            cand = fs["candidates"].get(ref)
            if not cand:
                continue
            cid = "PC-" + ref
            exists = self.db.execute("SELECT 1 FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone()
            if not exists and not self.allows("candidates", mode):
                continue                                                   # observe-only / rollback-only / paused: findings are recorded, no candidate is created
            if not exists:
                changes = json.loads(cand["mutation"])
                rt = routing.route(routing.category_of(changes) or "MULTI_CATEGORY")
                origin = fs["origin"].get(ref, {}).get("origin")
                family = digest(sorted((k, 1 if v[1] > v[0] else -1) for k, v in changes.items()))[:16]
                self.db.execute("INSERT INTO pm_candidates VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (cid, fid, rt["category"], rt["destination"] or "NONE", self.proto["bundle"]["scope"], dump(changes), cand["parent_policy"],
                                                                                              ref, "AUTONOMOUS", family, None, self.now))
                LC.transition(self.db, self.now, cid, "DISCOVERED", "promotion-lab", f"found in Fusion ({origin or 'UNKNOWN'} origin)", "discover", None, self.proto["protocol"])
                LC.transition(self.db, self.now, cid, "EVIDENCE_SCREENING", "promotion-lab", "evidence eligibility screening", "screen", None, self.proto["protocol"])
                if not rt["supported"]:
                    LC.transition(self.db, self.now, cid, "RESEARCH_ONLY", "promotion-lab", f"unsupported candidate type: {rt['blocker']}", "route", dict(route=rt), self.proto["protocol"], [rt["blocker"]])
                else:
                    LC.transition(self.db, self.now, cid, "CANDIDATE_CREATED", "promotion-lab", "supported bounded Fusion parameter change", "create", dict(route=rt), self.proto["protocol"])
                made += 1
            if LC.current(self.db, cid) in (None, "RESEARCH_ONLY", "INELIGIBLE", "DUPLICATE"):
                if LC.current(self.db, cid) == "RESEARCH_ONLY" and self.allows("candidates", mode) and routing.route(self.db.execute("SELECT category FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone()[0])["supported"]:
                    LC.transition(self.db, self.now, cid, "EVIDENCE_SCREENING", "promotion-lab", "mode now allows candidates", f"rescreen:{mode}", None, self.proto["protocol"])
                    LC.transition(self.db, self.now, cid, "CANDIDATE_CREATED", "promotion-lab", "supported bounded Fusion parameter change", f"create:{mode}", None, self.proto["protocol"])
                else:
                    continue
            moved += self._follow_fusion(cid, cand, fs)
            if cand["status"] in ("ACTIVE", "PROMOTION_ELIGIBLE", "PROMOTED"):
                self._bundle_for(fs, cand)
        return dict(created=made, moved=moved)

    def _fusion_findings(self):
        rows = self.db.execute("""SELECT f.finding_id,f.candidate_ref FROM pm_findings f WHERE f.producer='fusion' AND f.candidate_ref IS NOT NULL
                                  AND NOT EXISTS(SELECT 1 FROM pm_finding_status s WHERE s.finding_id=f.finding_id AND s.status='SUPERSEDED') ORDER BY f.first_seen_ms,f.finding_id""").fetchall()
        return [(r["finding_id"], dict(candidate_ref=r["candidate_ref"])) for r in rows]

    def _follow_fusion(self, cid, cand, fs):
        st, stage = cand["status"], cand["stage"]
        pf = "fusion-challenger-" + cand["candidate_id"].split("-")[1]
        if st == "REJECTED":
            hist = stage in ("HISTORICAL_SCREEN", "WALK_FORWARD") or self._rejected_at_screen(cand["candidate_id"], fs)
            return self.walk(cid, PATHS["REJECTED_HISTORICAL" if hist else "REJECTED_REVIEW"], "rejected in Fusion's own lifecycle")
        if st == "PROMOTION_ELIGIBLE":
            return self.walk(cid, PATHS["ELIGIBLE"], "Fusion's independent evaluation reached VALIDATED_IMPROVEMENT; authorisation is separate")
        if st == "PROMOTED":
            n = self.walk(cid, PATHS["ACTIVE"], "Fusion promoted this challenger to primary")
            if fs["primary"] == pf and any(t["to_state"] == "PAPER_ACTIVE" for t in LC.history(self.db, cid)):
                if self.db.execute("SELECT 1 FROM pm_receipts r JOIN pm_requests q ON q.request_id=r.request_id WHERE q.candidate_id=? AND r.verified=1", (cid,)).fetchone() or not self.db.execute(
                        "SELECT 1 FROM pm_requests WHERE candidate_id=?", (cid,)).fetchone():
                    n += self.walk(cid, ["MONITORING"], "promotion verified; post-promotion monitoring")
            return n
        if st == "ROLLED_BACK":
            n = self.walk(cid, PATHS["ROLLED_BACK"], "rolled back")
            if n:
                DB.set_meta(self.db, "cooldown_until_ms", str(self.now + int(self.proto["promotion"]["cooldown_hours_after_rollback"] * HOUR_MS)))
            return n
        if st == "ACTIVE":
            return self.walk(cid, PATHS["SHADOW" if stage in ("PROSPECTIVE_SHADOW", "MONITORING") or pf in fs["portfolios"] else "WALK_FORWARD" if stage == "WALK_FORWARD" else "HISTORICAL_SCREEN"], "synchronised from Fusion")
        return 0

    def _rejected_at_screen(self, ref, fs):
        return not any(p for p in fs["portfolios"] if p == "fusion-challenger-" + ref.split("-")[1])

    # ---- promotion --------------------------------------------------------------------------------------------------------------------------------
    def champion_version(self):
        r = self.db.execute("SELECT max(b.version) FROM pm_bundles b JOIN pm_transitions t ON t.candidate_id=b.candidate_id AND t.to_state='PAPER_ACTIVE' WHERE NOT EXISTS("
                            "SELECT 1 FROM pm_transitions x WHERE x.candidate_id=b.candidate_id AND x.to_state='ROLLED_BACK')").fetchone()[0]
        return r or 0

    def cooldown_until(self):
        return int(DB.meta(self.db, "cooldown_until_ms", "0"))

    def evaluate_promotions(self, fs, reports, mode):
        out = dict(evaluated=0, issued=0, blocked={})
        pending = [r for r in self.db.execute("SELECT DISTINCT request_id FROM pm_requests q WHERE kind='AUTHORISE_PROMOTION' AND NOT EXISTS(SELECT 1 FROM pm_requests x WHERE x.request_id=q.request_id AND x.state IN ('CONSUMED','REJECTED','EXPIRED','SUPERSEDED'))")]
        receiver_ok = FV.receiver_available(self.paths)
        for c in self.db.execute("SELECT * FROM pm_candidates ORDER BY created_ms").fetchall():
            if LC.current(self.db, c["candidate_id"]) not in ("PROSPECTIVE_SHADOW_RUNNING", "INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE"):
                continue
            cand = fs["candidates"].get(c["fusion_candidate_id"])
            if not cand:
                continue
            bundle = self._bundle_for(fs, cand)
            pf = "fusion-challenger-" + cand["candidate_id"].split("-")[1]
            key = next((k for k in reports if k[0] == "MATCHED_SINCE_START" and k[1] == pf), None)
            report = dict(reports[key], versus=key[2]) if key else None
            perm = self._permission(cand["candidate_id"])
            attempts = self.db.execute("SELECT count(*) FROM pm_candidates WHERE family=? AND candidate_id<>? AND EXISTS(SELECT 1 FROM pm_transitions t WHERE t.candidate_id=pm_candidates.candidate_id AND t.to_state IN ('REVIEW_REJECTED','ROLLED_BACK','HISTORICAL_REJECTED'))",
                                       (c["family"], c["candidate_id"])).fetchone()[0]
            ok, results = GATE.evaluate(self.proto, candidate=cand, fusion_state=fs, report=report, bundle=bundle or {}, finding_permission=perm, mode_allows=self.allows("authorise", mode),
                                        pending_requests=[p for p in pending if not self._same_candidate(p["request_id"], c["candidate_id"])], cooldown_until_ms=self.cooldown_until(), attempts=attempts, now_ms=self.now,
                                        protocol_sha_ok=self.protocol_ok, receiver_ok=receiver_ok, integrity=self._integrity_requirements())
            out["evaluated"] += 1
            self.check(c["candidate_id"], fs["primary"], "GATE_PASSED" if ok else "GATE_BLOCKED", results)
            if not ok:
                for r in results:
                    if not r["passed"]:
                        out["blocked"][r["requirement"]] = out["blocked"].get(r["requirement"], 0) + 1
                continue
            # every requirement passed: one authorisation, bound to this bundle and this champion
            rid = "A-" + digest([c["candidate_id"], bundle["digest"], fs["champion_policy"]])[:24]
            if self.db.execute("SELECT 1 FROM pm_requests WHERE request_id=?", (rid,)).fetchone():
                continue
            if LC.current(self.db, c["candidate_id"]) != "PROMOTION_ELIGIBLE":
                self.walk(c["candidate_id"], ["INDEPENDENT_REVIEW", "PROMOTION_ELIGIBLE"], "every promotion requirement passed", dict(results=results), engine="promotion-lab")
            self._write_request(rid, c["candidate_id"], bundle, fs, mode, report)
            out["issued"] += 1
        return out

    def _integrity_requirements(self):
        from .evolution import integrity as INTEG
        try:
            return INTEG.gate(self.db)
        except Exception as e:                                                      # an unassessable state is a failed requirement, never a pass
            return [dict(requirement="EVIDENCE_INTEGRITY_CLEAR", passed=False, detail=f"evidence integrity could not be assessed: {type(e).__name__}")]

    def _same_candidate(self, request_id, cid):
        r = self.db.execute("SELECT 1 FROM pm_requests WHERE request_id=? AND candidate_id=?", (request_id, cid)).fetchone()
        return bool(r)

    def _permission(self, fusion_candidate_id):
        """Paper-promotion permission of the NEWEST evidence screen for this Fusion candidate (an older, weaker revision never decides)."""
        r = self.db.execute("""SELECT e.permitted FROM pm_findings f JOIN pm_evidence e ON e.finding_id=f.finding_id WHERE f.producer='fusion' AND f.candidate_ref=?
                               ORDER BY f.first_seen_ms DESC,f.rowid DESC LIMIT 1""", (fusion_candidate_id,)).fetchone()
        return json.loads(r[0])["permitted"]["PAPER_PROMOTION"] if r else "NO"

    def _write_request(self, rid, cid, bundle, fs, mode, report):
        now = self.now
        doc = dict(request_version=1, request_id=rid, kind="AUTHORISE_PROMOTION", candidate_id=self.db.execute("SELECT fusion_candidate_id FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone()[0],
                   policy_id=bundle["policy_id"], params_digest=bundle["params_digest"], champion_policy_id=fs["champion_policy"], mode=mode, max_leverage=MAX_LEVERAGE, real_trading=False, issued_ms=now,
                   expires_ms=now + int(self.proto["promotion"]["request_validity_hours"] * HOUR_MS), evidence_digest=digest(dict(report=report, bundle=bundle["digest"])), controller=SOFTWARE_VERSION)
        self.paths.requests.mkdir(parents=True, exist_ok=True)
        tmp = self.paths.requests / f".{rid}.tmp"
        tmp.write_text(json.dumps(doc, sort_keys=True))
        tmp.replace(self.paths.requests / f"{rid}.json")
        self.db.execute("INSERT INTO pm_requests(request_id,candidate_id,kind,state,at_ms,body) VALUES(?,?,?,?,?,?)", (rid, cid, "AUTHORISE_PROMOTION", "ISSUED", now, dump(dict(request=doc, bundle=bundle["digest"]))))

    # ---- receipts ---------------------------------------------------------------------------------------------------------------------------------
    def verify_receipts(self, fs):
        out = dict(verified=0, mismatched=0, pending=0)
        for q in self.db.execute("SELECT DISTINCT request_id,candidate_id FROM pm_requests WHERE kind='AUTHORISE_PROMOTION'").fetchall():
            rid, cid = q["request_id"], q["candidate_id"]
            if self.db.execute("SELECT 1 FROM pm_receipts WHERE request_id=? AND kind='ACTIVATION'", (rid,)).fetchone():
                continue
            seen = FV.request_state(self.paths, rid)
            if seen is None:
                if self.now > json.loads(self.db.execute("SELECT body FROM pm_requests WHERE request_id=? AND state='ISSUED'", (rid,)).fetchone()[0])["request"]["expires_ms"]:
                    self.db.execute("INSERT OR IGNORE INTO pm_requests(request_id,candidate_id,kind,state,at_ms,body) VALUES(?,?,?,?,?,?)", (rid, cid, "AUTHORISE_PROMOTION", "EXPIRED", self.now, dump(dict(reason="Fusion never received it")))
                                    )
                out["pending"] += 1
                continue
            self.db.execute("INSERT OR IGNORE INTO pm_requests(request_id,candidate_id,kind,state,at_ms,body) VALUES(?,?,?,?,?,?)", (rid, cid, "AUTHORISE_PROMOTION", seen["state"], self.now, dump(seen)))
            if seen["state"] != "CONSUMED":
                continue
            bundle = json.loads(self.db.execute("SELECT b.body FROM pm_bundles b WHERE b.candidate_id=? ORDER BY version DESC LIMIT 1", (cid,)).fetchone()[0])
            pf = "fusion-challenger-" + cid.split("-")[-1]
            pol = fs["policies"].get(fs["portfolios"].get(fs["primary"], {}).get("policy_id"))
            seen_decisions = [d for d in FV.decisions_since(self.paths, fs["primary"], seen["at_ms"]) if d["policy_id"] == bundle["policy_id"]]
            ok = fs["primary"] == pf and pol is not None and BUN.params_digest(pol["params"]) == bundle["params_digest"] and pol["policy_id"] == bundle["policy_id"]
            if ok and not seen_decisions:
                out["pending"] += 1                                        # Fusion switched; we wait for its first decision under the new policy before calling it a verified activation
                continue
            observed = dict(primary=fs["primary"], expected_portfolio=pf, policy_in_use=pol["policy_id"] if pol else None, expected_policy=bundle["policy_id"], digest_match=bool(pol and BUN.params_digest(pol["params"]) == bundle["params_digest"]),
                            decisions_under_policy=len(seen_decisions), previous_champion=fs["previous"])
            self.db.execute("INSERT INTO pm_receipts(request_id,kind,verified,observed,at_ms) VALUES(?,?,?,?,?)", (rid, "ACTIVATION", 1 if ok else 0, dump(observed), self.now))
            out["verified" if ok else "mismatched"] += 1
            if ok:
                self.walk(cid, ["MONITORING"], "activation receipt verified: Fusion decided under the promoted policy", observed, engine="promotion-lab")
            else:
                self._safety_rollback("ACTIVATION_RECEIPT_MISMATCH", fs, observed)
        return out

    # ---- monitoring and rollback ------------------------------------------------------------------------------------------------------------------
    def _safety_rollback(self, reason, fs, evidence):
        if reason not in self.proto["safety_reasons"]:
            raise ValueError(reason)
        if not self.allows("rollback"):
            self.incident("rollback_needed_but_not_permitted", reason, f"mode {self.mode()} does not allow rollback requests")
            return None
        rid = "R-" + digest([reason, fs["primary"], fs["previous"], self.now // (4 * HOUR_MS)])[:24]
        if self.db.execute("SELECT 1 FROM pm_requests WHERE request_id=?", (rid,)).fetchone():
            return rid
        now = self.now
        doc = dict(request_version=1, request_id=rid, kind="SAFETY_ROLLBACK", reason=reason, from_portfolio=fs["primary"], to_portfolio=fs["previous"] or "fusion-frozen-baseline", max_leverage=MAX_LEVERAGE,
                   real_trading=False, issued_ms=now, expires_ms=now + 12 * HOUR_MS, evidence_digest=digest(evidence), controller=SOFTWARE_VERSION)
        self.paths.requests.mkdir(parents=True, exist_ok=True)
        tmp = self.paths.requests / f".{rid}.tmp"
        tmp.write_text(json.dumps(doc, sort_keys=True))
        tmp.replace(self.paths.requests / f"{rid}.json")
        cid = self._champion_candidate(fs)
        if cid:
            self.db.execute("INSERT INTO pm_requests(request_id,candidate_id,kind,state,at_ms,body) VALUES(?,?,?,?,?,?)", (rid, cid, "SAFETY_ROLLBACK", "ISSUED", now, dump(dict(request=doc, evidence=evidence))))
        return rid

    def _champion_candidate(self, fs):
        pol = fs["portfolios"].get(fs["primary"], {}).get("policy_id")
        r = self.db.execute("SELECT c.candidate_id FROM pm_candidates c JOIN pm_bundles b ON b.candidate_id=c.candidate_id WHERE b.policy_id=? ORDER BY b.version DESC LIMIT 1", (pol,)).fetchone()
        return r[0] if r else None

    def monitor(self, fs, reports, mode):
        out = dict(checked=0, safety=[], performance=None)
        cid = self._champion_candidate(fs)
        if not cid or LC.current(self.db, cid) not in ("MONITORING", "PAPER_ACTIVE", "PAPER_CANARY", "DETERIORATION_DETECTED"):
            return out
        out["checked"] = 1
        b = json.loads(self.db.execute("SELECT body FROM pm_bundles WHERE candidate_id=? ORDER BY version DESC LIMIT 1", (cid,)).fetchone()[0])
        pol = fs["policies"][fs["portfolios"][fs["primary"]]["policy_id"]]
        par = fs["policies"].get(self.db.execute("SELECT parent_policy FROM pm_candidates WHERE candidate_id=?", (cid,)).fetchone()[0])
        reason = None
        try:
            BUN.validate(self.proto, b, par["params"] if par else None, pol["params"] if par else None)
        except BUN.BundleError as e:
            reason = "INVALID_POLICY_DIGEST" if "digest" in str(e) else "UNAUTHORIZED_POLICY_CHANGE"
        if reason is None and fs.get("entries_paused"):
            reason = None
        bad = [d for d in FV.decisions_since(self.paths, fs["primary"], 0, 2000) if not (0 <= int(d["leverage"]) <= MAX_LEVERAGE)]
        if reason is None and bad:
            reason = "LEVERAGE_LIMIT_VIOLATION"
        if reason:
            out["safety"].append(reason)
            self.check(cid, fs["previous"], "SAFETY_FAILURE", dict(reason=reason))
            if LC.current(self.db, cid) != "DETERIORATION_DETECTED":
                self.walk(cid, ["DETERIORATION_DETECTED"], f"safety failure {reason}", dict(reason=reason), engine="promotion-lab")
            self._safety_rollback(reason, fs, dict(reason=reason, candidate=cid))
            return out
        if fs["previous"]:
            key = ("MATCHED_SINCE_START", fs["primary"], fs["previous"])
            rep = reports.get(key)
            base = FV.promotion_baseline(self.paths, fs["primary"])
            if rep and base is not None:
                m = self.proto["monitoring"]
                total = rep["body"].get("matched") or 0
                post = total - base["matched"]                         # only decisions made after the promotion count against (or for) the new champion
                verdict = "MONITORING_INSUFFICIENT" if post < m["min_post_promotion_matched"] else "DETERIORATING" if rep["conclusion"] == m["rollback_conclusion"] else "NOT_DETERIORATING"
                out["performance"] = dict(conclusion=rep["conclusion"], matched=total, post_promotion_matched=post, verdict=verdict)
                self.check(cid, fs["previous"], verdict, dict(conclusion=rep["conclusion"], post_promotion_matched=post, body=rep["body"]))
                if verdict == "DETERIORATING":
                    if LC.current(self.db, cid) in ("MONITORING", "PAPER_ACTIVE", "PAPER_CANARY"):
                        self.walk(cid, ["DETERIORATION_DETECTED"], "independent evaluator reports FUSION_UNDERPERFORMING against the previous champion", dict(report=rep), engine="promotion-lab")
                    self._safety_rollback("PERFORMANCE_DETERIORATION", fs, dict(report=rep))
        return out
