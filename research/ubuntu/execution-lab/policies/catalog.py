"""The approved, bounded policy library and its staged experimental design.

Stage 0  Central original (actual) and an immediate-entry replay through the simulator (calibration of the simulator itself).
Stage 1  Entry policies varied; leverage, margin and exit held at Central's.
Stage 2  Exit policies varied; entry, leverage and margin held at Central's.
Stage 3  Fixed alternative leverage; entry and exit held at Central's.
Stage 4  Learned selectors (adaptive entry / stop / profit / execution) and the risk-engine-constrained execution policy.
Each component is therefore measured on its own before any combination is credited. Parameters come only from the frozen protocol's library."""
import hashlib
import json


def _cfg_hash(entry, exit_, risk):
    return hashlib.sha256(json.dumps([entry, exit_, risk], sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]


def _label(ms):
    return f"{ms // 60000}m"


def library(proto):
    el, xl = proto["entry_library"], proto["exit_library"]
    out = []
    CE, RC = {"kind": "central"}, {"source": "central"}
    IMM = {"kind": "immediate"}

    def add(pid, kind, stage, entry, exit_, risk, role="challenger", requires=None, sep=0):
        out.append(dict(policy_id=pid + "@1", kind=kind, stage=stage, entry_cfg=entry, exit_cfg=exit_, risk_cfg=risk, role=role, requires=requires, separate_objective=sep,
                        config_hash=_cfg_hash(entry, exit_, risk)))

    add("central_original", "central_actual", 0, dict(IMM, executor="central_actual"), dict(CE, executor="central_actual"), dict(RC, executor="central_actual"), role="incumbent")
    add("immediate_entry", "replay", 0, IMM, CE, RC, role="benchmark")
    for d in el["delays_ms"]:
        add(f"entry_delay_{_label(d)}", "entry", 1, {"kind": "delay", "delay_ms": d}, CE, RC)
    for k in ("confirm", "pullback", "breakout", "retest", "stabilize", "liquidity", "reduced", "staged"):
        add(f"entry_{k}", "entry", 1, {"kind": k}, CE, RC)
    for h in xl["fixed_hold_ms"]:
        add(f"exit_hold_{_label(h)}", "exit", 2, IMM, {"kind": "fixed_hold", "hold_ms": h}, RC, sep=1)      # shortens Central's objective: compared separately
    for b in xl["stop_bps"]:
        add(f"exit_stop_{b}bp", "exit", 2, IMM, {"kind": "stop_take", "stop_bps": b}, RC)
    for b in xl["take_bps"]:
        add(f"exit_take_{b}bp", "exit", 2, IMM, {"kind": "stop_take", "take_bps": b}, RC)
    add("exit_stop100_take120", "exit", 2, IMM, {"kind": "stop_take", "stop_bps": 100, "take_bps": 120}, RC)
    add("exit_vol_stop", "exit", 2, IMM, {"kind": "stop_take", "vol_k_stop": xl["vol_stop_k"]}, RC)
    add("exit_vol_target", "exit", 2, IMM, {"kind": "stop_take", "vol_k_take": xl["vol_target_k"]}, RC)
    add("exit_vol_stop_target", "exit", 2, IMM, {"kind": "stop_take", "vol_k_stop": xl["vol_stop_k"], "vol_k_take": xl["vol_target_k"]}, RC)
    for b in xl["trail_bps"]:
        add(f"exit_trail_{b}bp", "exit", 2, IMM, {"kind": "trailing", "trail_bps": b}, RC)
    add("exit_structure", "exit", 2, IMM, {"kind": "structure"}, RC)
    add("exit_thesis", "exit", 2, IMM, {"kind": "prediction"}, RC, requires="later_forecasts")
    add("exit_regime", "exit", 2, IMM, {"kind": "regime"}, RC, requires="regime")
    add("exit_time_decay", "exit", 2, IMM, {"kind": "time_decay"}, RC)
    add("exit_partial_trail", "exit", 2, IMM, {"kind": "partial", "then_trail_bps": xl["trail_bps"][0]}, RC)
    add("exit_partial", "exit", 2, IMM, {"kind": "partial"}, RC)
    add("exit_risk_budget", "exit", 2, IMM, {"kind": "risk_budget"}, RC)
    add("exit_hybrid", "exit", 2, IMM, {"kind": "hybrid", "trail_bps": xl["trail_bps"][-1]}, RC)
    for k in (1, 2, 3, 5):
        add(f"fixed_leverage_{k}x", "leverage", 3, IMM, CE, {"source": "fixed", "leverage": k, "margin_usd": 500})
    entry_pool = [p["policy_id"] for p in out if p["kind"] == "entry"]
    stop_pool = [p["policy_id"] for p in out if p["policy_id"].startswith(("exit_stop_", "exit_vol_stop", "exit_trail_", "exit_hybrid", "exit_risk"))]
    profit_pool = [p["policy_id"] for p in out if p["policy_id"].startswith(("exit_take_", "exit_vol_target", "exit_partial"))]
    all_exit = stop_pool + profit_pool
    add("adaptive_entry", "adaptive", 4, {"kind": "adaptive", "pool": entry_pool, "baseline": "immediate_entry@1"}, CE, RC)
    add("adaptive_stop", "adaptive", 4, IMM, {"kind": "adaptive", "pool": stop_pool, "baseline": "immediate_entry@1"}, RC)
    add("adaptive_profit", "adaptive", 4, IMM, {"kind": "adaptive", "pool": profit_pool, "baseline": "immediate_entry@1"}, RC)
    add("adaptive_execution", "adaptive", 4, {"kind": "adaptive", "pool": entry_pool, "baseline": "immediate_entry@1"},
        {"kind": "adaptive", "pool": all_exit, "baseline": "immediate_entry@1"}, RC)
    add("adaptive_risk_execution", "adaptive", 4, {"kind": "adaptive", "pool": entry_pool, "baseline": "immediate_entry@1"},
        {"kind": "adaptive", "pool": all_exit, "baseline": "immediate_entry@1"}, {"source": "risk_engine"}, requires="risk")
    return out


def validate_policy(cfg, proto):
    """Raise unless the configuration is built only from approved library components. No arbitrary code, no unapproved parameter, no leverage above 20."""
    from entry import policies as ent
    from exits import policies as ex
    from simulation.limits import check_leverage
    e, x, r = cfg["entry_cfg"], cfg["exit_cfg"], cfg["risk_cfg"]
    if e.get("kind") != "adaptive":
        ent.make(e, proto)
    if x.get("kind") != "adaptive":
        ex.make(x, proto)
    if r.get("source") not in ("central", "fixed", "risk_engine"):
        raise ValueError("unknown risk source")
    if r.get("source") == "fixed":
        check_leverage(r["leverage"], allow_zero=False)
        if not 0 < float(r["margin_usd"]) <= 5000:
            raise ValueError("margin outside the approved range")
    return True
