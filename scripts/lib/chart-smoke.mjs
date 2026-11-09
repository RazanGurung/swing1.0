// Temporary upstream gateway failures may recover through the owned retry
// ladder. Static failures and application errors must still fail acceptance.
export function isRecoverableUpstreamFailure(entry = {}) {
  return [502, 504].includes(Number(entry.status))
    && /\/api\/(?:hl|chart-candles)$/.test(String(entry.url || ''));
}

export function sameIndicatorInputs(before = {}, after = {}) {
  const fingerprint = debug => JSON.stringify({
    revision: debug.candleSnapshotRevision,
    display: debug.indicatorSource?.signature,
    rvwap: debug.rvwapIndicatorSource?.signature,
    rvwapLoadedAt: debug.rvwapSource?.loadedAt,
    rvwapStatus: debug.rvwapSource?.status,
  });
  return fingerprint(before) === fingerprint(after);
}

export function resizePreservesTimeWindow(before, after, tolerance = 0.5) {
  const oldRange = before?.visibleTimeRange;
  const newRange = after?.visibleTimeRange;
  const oldLogical = before?.visibleLogicalRange;
  const newLogical = after?.visibleLogicalRange;
  if (!oldRange || !newRange || !oldLogical || !newLogical) return false;
  const growth = Number(after.exchangeCandleCount) - Number(before.exchangeCandleCount);
  const prepended = growth > 0
    && Number(after.firstExchangeCandle?.t) < Number(before.firstExchangeCandle?.t)
    && Number(after.lastExchangeCandle?.t) === Number(before.lastExchangeCandle?.t)
    ? growth : 0;
  const deltas = ['from', 'to'].map(key => Math.abs(Number(newLogical[key]) - prepended - Number(oldLogical[key])));
  if (!deltas.every(delta => Number.isFinite(delta) && delta <= tolerance)) return false;
  if (Number(oldRange.from) === Number(newRange.from) && Number(oldRange.to) === Number(newRange.to)) return true;

  // LWC 5.2.1 floors/ceils fractional logical bounds for its visible time
  // range. 3307 -> 3306.9999999999995 can include one adjacent timestamp even
  // though the viewport has not moved. Only admit that precise boundary case.
  if (prepended || !deltas.every(delta => delta <= 1e-8)
    || before.exchangeCandleCount !== after.exchangeCandleCount
    || before.firstExchangeCandle?.t !== after.firstExchangeCandle?.t
    || before.lastExchangeCandle?.t !== after.lastExchangeCandle?.t
    || before.timeframe !== after.timeframe) return false;
  const interval = /^(\d+)([mhdw])$/.exec(String(before.timeframe));
  if (!interval) return false;
  const width = Number(interval[1]) * ({ m: 60, h: 3600, d: 86400, w: 604800 })[interval[2]];
  return ['from', 'to'].every(key => {
    const timeDelta = Number(newRange[key]) - Number(oldRange[key]);
    if (timeDelta === 0) return true;
    const quantize = key === 'from' ? Math.floor : Math.ceil;
    const indexDelta = quantize(Number(newLogical[key])) - quantize(Number(oldLogical[key]));
    return Number.isFinite(timeDelta) && Math.abs(timeDelta) <= width
      && Math.abs(indexDelta) === 1 && Math.sign(timeDelta) === Math.sign(indexDelta);
  });
}
