"""Immutable, typed policy bundles. A bundle can only say 'these predeclared numeric Fusion parameters move by these bounded steps'; there is no field that could carry code, SQL, a script, a
leverage rule or a gate. The digest binds the bundle to the exact parameters Fusion stores."""
import json
import math

from .config import MAX_LEVERAGE, dump, digest

BUNDLE_KEYS = {"policy_id", "version", "parent_version", "candidate_id", "scope", "changes", "parent_params_digest", "params_digest", "evidence_references", "evaluation_reference",
               "effective_from", "rollback_version", "maximum_leverage", "real_trading", "digest"}


class BundleError(ValueError):
    pass


def params_digest(params):
    """Same definition as fusion-lab/receiver.py so the two sides agree byte for byte."""
    import hashlib
    return hashlib.sha256(dump(params).encode()).hexdigest()


def check_changes(protocol, parent_params, new_params):
    """Raises BundleError unless new_params is parent_params with only allowed, bounded, small numeric steps."""
    b = protocol["bundle"]
    if set(parent_params) != set(new_params):
        raise BundleError("a policy cannot add or remove a rule")
    changes = {}
    for k in sorted(new_params):
        if new_params[k] == parent_params[k]:
            continue
        if k in b["never_changeable"]:
            raise BundleError(f"{k} can never be changed by a candidate")
        if k not in b["allowed_parameters"]:
            raise BundleError(f"{k} is not a predeclared changeable parameter")
        old, new = parent_params[k], new_params[k]
        if isinstance(old, bool) or isinstance(new, bool) or not isinstance(old, (int, float)) or not isinstance(new, (int, float)) or not math.isfinite(new):
            raise BundleError(f"{k} must be a finite number")
        lo, hi = b["allowed_parameters"][k]
        if not lo <= new <= hi:
            raise BundleError(f"{k}={new} is outside its bound [{lo}, {hi}]")
        if old and abs(new - old) > abs(old) * b["max_step_fraction"] + 1e-9:
            raise BundleError(f"{k}: the step exceeds {b['max_step_fraction']:.0%} of the current value")
        changes[k] = [old, new]
    if not changes:
        raise BundleError("the candidate changes nothing")
    if new_params.get("fixed_leverage") != parent_params.get("fixed_leverage"):
        raise BundleError("fixed_leverage can never be changed")
    return changes


def build(protocol, candidate_id, policy_id, parent_params, new_params, version, parent_version, rollback_version, evidence_references=(), evaluation_reference=None):
    changes = check_changes(protocol, parent_params, new_params)
    body = dict(policy_id=policy_id, version=int(version), parent_version=parent_version, candidate_id=candidate_id, scope=protocol["bundle"]["scope"], changes=changes,
                parent_params_digest=params_digest(parent_params), params_digest=params_digest(new_params), evidence_references=sorted(evidence_references), evaluation_reference=evaluation_reference,
                effective_from=None, rollback_version=rollback_version, maximum_leverage=MAX_LEVERAGE, real_trading=False)
    body["digest"] = digest({k: v for k, v in body.items() if k != "digest"})
    return body


def validate(protocol, bundle, parent_params=None, new_params=None):
    """Full re-validation of a stored bundle: structure, ceiling, scope, digest, and (when given) the actual parameters."""
    if not isinstance(bundle, dict) or set(bundle) != BUNDLE_KEYS:
        raise BundleError("the bundle has unexpected or missing fields")
    if bundle["maximum_leverage"] != MAX_LEVERAGE or bundle["real_trading"] is not False or bundle["scope"] != protocol["bundle"]["scope"]:
        raise BundleError("the bundle breaks the leverage ceiling, the paper-only rule or the scope")
    if digest({k: v for k, v in bundle.items() if k != "digest"}) != bundle["digest"]:
        raise BundleError("the bundle digest does not match its content")
    if parent_params is not None and new_params is not None:
        if check_changes(protocol, parent_params, new_params) != bundle["changes"]:
            raise BundleError("the bundle's changes are not the parameters' actual changes")
        if bundle["params_digest"] != params_digest(new_params) or bundle["parent_params_digest"] != params_digest(parent_params):
            raise BundleError("the bundle does not describe these parameters")
    return True


def loads(text):
    try:
        return json.loads(text)
    except ValueError as e:
        raise BundleError(f"the bundle is corrupted: {e}")
