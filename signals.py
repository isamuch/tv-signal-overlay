"""EMA crossover signal (default EMA12 / EMA26)."""


def ema(values, period):
    """Exponential moving average, seeded with the SMA of the first `period` values
    (same as TradingView's ta.ema). Returns a list aligned with `values`, None until ready."""
    out = [None] * len(values)
    if period < 1 or len(values) < period:
        return out
    k = 2 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def ema_cross_signal(closes, fast=12, slow=26):
    """Return {"side", "bars_since", "cross_index", "fast", "slow"} or None.

    side        - BUY while EMA fast is above EMA slow, SELL while below
    bars_since  - bars since the last crossover (0 = crossed on the latest bar),
                  None if no cross happened within the loaded history
    cross_index - index in `closes` of the first bar of the current signal, or None

    Returns None when the periods are invalid (need 1 <= fast < slow) or there is not
    enough data. None values in `closes` are dropped (callers should pass clean data so
    cross_index lines up with their bars).
    """
    if not (isinstance(fast, int) and isinstance(slow, int)) or not 1 <= fast < slow:
        return None
    if any(c is None for c in closes):
        closes = [c for c in closes if c is not None]
    if len(closes) < slow + 1:
        return None
    f, s = ema(closes, fast), ema(closes, slow)
    diff = [a - b if a is not None and b is not None else None for a, b in zip(f, s)]
    last = diff[-1]
    side = "BUY" if last > 0 else "SELL"
    bars_since = 0
    for i in range(len(diff) - 1, 0, -1):
        prev = diff[i - 1]
        if prev is None:
            bars_since = None  # no cross within the loaded history
            break
        if (prev > 0) != (diff[i] > 0):
            break
        bars_since += 1
    cross_index = None if bars_since is None else len(closes) - 1 - bars_since
    return {"side": side, "bars_since": bars_since, "cross_index": cross_index,
            "fast": f[-1], "slow": s[-1]}
