import { preserveChartViewport } from './chart-viewport.js';

function overlayTimeScale(getChart) {
  try {
    return getChart?.()?.timeScale?.() || null;
  } catch {
    return null;
  }
}

/**
 * Live overlay mutate: update() in place, and on LC 5.2.1
 * "Value is null" rebuild with setData + restore the visible range.
 */
function mutateOverlaySeries(series, point, { rebuild, getChart } = {}) {
  if (!series || !point) return false;
  const chart = typeof getChart === 'function' ? getChart() : null;
  try {
    series.update(point);
    return true;
  } catch (err) {
    const data = typeof rebuild === 'function' ? rebuild() : null;
    if (!Array.isArray(data) || data.length === 0) {
      console.warn('[chart] overlay series.update() failed:', err);
      return false;
    }
    const timeScale = overlayTimeScale(getChart);
    try {
      try { chart?.clearCrosshairPosition?.(); } catch {}
      preserveChartViewport(timeScale, () => series.setData(data));
      return true;
    } catch {
      console.warn('[chart] overlay series.update() failed:', err);
      return false;
    }
  }
}

export {
  mutateOverlaySeries,
};
