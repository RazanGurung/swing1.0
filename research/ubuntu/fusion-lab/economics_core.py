"""The ONE pure expected-value function that Fusion and the economics lab share. This file is byte-identical in `fusion-lab/economics_core.py` and
`economics-lab/economicslab/economics_core.py` (a test asserts equal digests), so the shadow calculation and the Fusion hook cannot drift apart.

Pure standard-library arithmetic: no I/O, no clock, no randomness. With every economics parameter at its default it reproduces Fusion's incumbent formula exactly:

    incumbent:  ev_unit = 2*|p_adj-0.5| * move_per_sigma * sigma_8h - cost

economics@1 generalises that expression without changing its structure:

    p_dir  = p_adj if long else 1-p_adj
    p_cal  = sigmoid(intercept + slope*logit(p_dir))             # probability calibration
    gross  = p_cal*win_scale*m*sigma_8h - (1-p_cal)*loss_scale*m*sigma_8h        # asymmetric payoff, m = move_per_sigma
    net    = gross - cost_scale*cost                                # `cost` is Fusion's own explicit cost estimate

Every parameter is bounded below; none can touch the 20x leverage ceiling. Parameters that are absent mean "incumbent".
"""
import math

VERSION = "economics@1"
DEFAULTS = {"calib_slope": 1.0, "calib_intercept": 0.0, "win_scale": 1.0, "loss_scale": 1.0, "cost_scale": 1.0}
BOUNDS = {"calib_slope": (0.25, 4.0), "calib_intercept": (-0.2, 0.2), "win_scale": (0.5, 2.5), "loss_scale": (0.5, 2.5), "cost_scale": (0.5, 1.5)}
_EPS = 1e-9


def _clamp(p):
    return min(1 - _EPS, max(_EPS, p))


def logit(p):
    p = _clamp(p)
    return math.log(p / (1 - p))


def sigmoid(x):
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    e = math.exp(x)
    return e / (1.0 + e)


def is_economics_params(params):
    """True when a policy's parameters ask for economics@1 behaviour (any approved key present)."""
    return isinstance(params, dict) and any(k in params for k in DEFAULTS)


def economics_params(params):
    """The effective economics parameters of a policy: approved keys only, defaults elsewhere."""
    out = dict(DEFAULTS)
    for k in DEFAULTS:
        if k in params and params[k] is not None:
            out[k] = float(params[k])
    return out


def validate(params):
    """Returns a list of error strings; empty when every present economics key is a finite number inside its bound."""
    errs = []
    for k, v in (params or {}).items():
        if k not in DEFAULTS:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            errs.append(f"{k} must be a finite number")
        elif not (BOUNDS[k][0] <= v <= BOUNDS[k][1]):
            errs.append(f"{k}={v} is outside the bound {BOUNDS[k]}")
    return errs


def calibrated_direction_probability(p_adj, side, e):
    p_dir = p_adj if side == 1 else 1.0 - p_adj
    return sigmoid(e["calib_intercept"] + e["calib_slope"] * logit(p_dir)), p_dir


def economics_ev_unit(p_adj, side, sigma_8h, cost, move_per_sigma, params=None):
    """Expected net return per unit notional under economics@1. Returns dict(ev_unit, gross, p_dir, p_cal, win_return, loss_return, cost_used)."""
    e = economics_params(params or {})
    p_cal, p_dir = calibrated_direction_probability(p_adj, side, e)
    m = move_per_sigma * sigma_8h
    win, loss = e["win_scale"] * m, e["loss_scale"] * m
    gross = p_cal * win - (1.0 - p_cal) * loss
    cost_used = e["cost_scale"] * cost
    return dict(ev_unit=gross - cost_used, gross=gross, p_dir=p_dir, p_cal=p_cal, win_return=win, loss_return=loss, cost_used=cost_used)


def break_even_probability(win_return, loss_return, cost):
    """The directional probability at which net expectation is exactly zero: p*win - (1-p)*loss = cost."""
    return (cost + loss_return) / (win_return + loss_return) if (win_return + loss_return) > 0 else None
