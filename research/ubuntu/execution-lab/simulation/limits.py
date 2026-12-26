"""The absolute leverage ceiling. A constant of the program, never a setting, never derived from a venue limit, never raised by a policy.
Invalid values are rejected, never clamped or rounded into range."""
import math

MAX_LEVERAGE = 20


class LeverageError(ValueError):
    pass


def check_leverage(value, allow_zero=True):
    """Return value as an int in 0..20 (1..20 when allow_zero is False), or raise LeverageError."""
    if isinstance(value, bool) or value is None:
        raise LeverageError(f"leverage must be a number, got {value!r}")
    if isinstance(value, int):
        n = value
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise LeverageError(f"leverage must be finite, got {value!r}")
        if value != int(value):
            raise LeverageError(f"fractional leverage is not approved: {value!r}")
        n = int(value)
    else:
        raise LeverageError(f"leverage must be an integer, got {type(value).__name__}")
    if n < 0:
        raise LeverageError(f"negative leverage: {n}")
    if n > MAX_LEVERAGE:
        raise LeverageError(f"leverage {n} exceeds the absolute ceiling of {MAX_LEVERAGE}")
    if n == 0 and not allow_zero:
        raise LeverageError("a position needs leverage of at least 1")
    return n
