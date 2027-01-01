// Browser-only regression, bundled with the release's library patch by the smoke runner.
import { ensureChart, getCandleSeries, removeChart, LineSeries, LineStyle } from '../../web/src/chart/lightweight-chart-core.js';
import { createVwapBandsOverlay } from '../../web/src/chart/vwap-bands.js';
import { createSeriesSyncController } from '../../web/src/chart/lightweight-chart-series.js';
import { createLiveCandleProjectionController } from '../../web/src/chart/live-candle-projection.js';

export async function verifyChartStability() {
  const checks = [];
  const check = (ok, label, detail) => checks.push({ ok: Boolean(ok), label, detail });
  const settle = () => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  document.body.innerHTML = '<div id="chartWrap" style="position:relative;width:1400px;height:600px"><div id="uplot-chart" style="width:100%;height:100%"></div></div>';
  const host = document.getElementById('chartWrap');
  const proto = CanvasRenderingContext2D.prototype;
  const methods = Object.fromEntries(['beginPath', 'moveTo', 'lineTo', 'stroke', 'fillRect'].map(key => [key, proto[key]]));
  const paths = new WeakMap(), rectangleCounts = new WeakMap();
  let strokes = [];
  let candleRects = 0;
  proto.fillRect = function(...args) {
    if (args[0] === 0 && args[1] === 0 && this.fillStyle !== '#ff9900') rectangleCounts.set(this, 0);
    if (this.fillStyle === '#ff9900') { candleRects = (rectangleCounts.get(this) || 0) + 1; rectangleCounts.set(this, candleRects); }
    return methods.fillRect.apply(this, args);
  };
  proto.beginPath = function(...args) { paths.set(this, []); return methods.beginPath.apply(this, args); };
  for (const key of ['moveTo', 'lineTo']) proto[key] = function(x, y) {
    paths.get(this)?.push([x, y]); return methods[key].apply(this, arguments);
  };
  proto.stroke = function(...args) {
    if (['#ff00ff', '#00ffff'].includes(this.strokeStyle)) {
      const rect = this.canvas.getBoundingClientRect();
      const hpr = this.canvas.width / rect.width, vpr = this.canvas.height / rect.height;
      strokes.push({ color: this.strokeStyle, dashed: this.getLineDash().length > 0, width: this.lineWidth / vpr,
        points: (paths.get(this) || []).map(([x,y]) => [x / hpr, y / vpr]) });
    }
    return methods.stroke.apply(this, args);
  };
  try {
    const chart = ensureChart(), candle = getCandleSeries(), ts = chart.timeScale();
    candle.applyOptions({ upColor: '#ff9900', downColor: '#ff9900', wickUpColor: '#ff9900', wickDownColor: '#ff9900' });
    ts.applyOptions({ minBarSpacing: 0.001, maxBarSpacing: 0 });
    const base = 1700006400;
    const candles = Array.from({ length: 20000 }, (_, i) => ({ t: (base + i * 300) * 1000, o: 100 + i / 1000, h: 102 + i / 1000, l: 98 + i / 1000, c: 100 + i / 1000, v: 10 }));
    candle.setData(candles.map(row => ({ time: row.t / 1000, open: row.o, high: row.h, low: row.l, close: row.c })));
    const source = candles.filter((_, i) => i % 48 === 0).map((row, i) => ({ ...row, h: row.h + Math.sin(i) * 0.5 }));
    const control = chart.addSeries(LineSeries, { color: '#00ffff', lineWidth: 2, lastValueVisible: false, priceLineVisible: false });
    control.setData(source.map(row => ({ time: row.t / 1000, value: row.c })));
    const lines = [];
    const adapter = Object.create(chart);
    adapter.addSeries = (...args) => { const line = chart.addSeries(...args); lines.push(line); return line; };
    const overlay = createVwapBandsOverlay({ getChart: () => adapter, getCandleSeries, LineSeries, LineStyle,
      options: { lookback: '7D', bandsVisible: true, vwap: { color: '#ff00ff', lineWidth: 2 } } });
    overlay.setCandles(source, 'BTC', '4h', 1, { displayCandles: candles, displayTimeframe: '5m' });
    const line = lines[0], original = JSON.stringify(line.data());
    const dpr = devicePixelRatio;
    const measure = async (label, change) => {
      strokes = []; candleRects = 0; change(); await settle();
      const path = strokes.filter(stroke => stroke.color === '#ff00ff' && !stroke.dashed).at(-1);
      const rows = line.data(), range = ts.getVisibleLogicalRange();
      const visible = rows.filter(row => { const i = ts.timeToIndex(row.time); return i >= range.from && i <= range.to; });
      const sample = visible.filter((_, i) => i % Math.max(1, Math.floor(visible.length / 7)) === 0);
      const tail = visible.at(-1); if (tail) sample.push(tail);
      const error = Math.max(...sample.map(row => {
        const x = ts.timeToCoordinate(row.time), y = line.priceToCoordinate(row.value);
        return Math.min(...(path?.points || []).map(([px, py]) => Math.hypot(px - x, py - y)));
      }));
      check(sample.length > 0 && error < 1, label + ': VWAP anchors match the drawn path', { error, vertices: path?.points.length });
      check(Math.abs((path?.width || 0) - 2) < 0.01 && JSON.stringify(rows) === original,
        label + ': stroke size and stored values stay fixed');
      const ray = strokes.filter(stroke => stroke.color === '#ff00ff' && stroke.dashed).at(-1);
      if (ray) {
        const last = rows.at(-1), [x, y] = ray.points[0];
        check(Math.abs(x - ts.timeToCoordinate(last.time)) < 1 && Math.abs(y - line.priceToCoordinate(last.value)) < 1,
          label + ': continuation starts at the confirmed endpoint');
      }
      return { range, candleRects, vertices: path?.points.length };
    };
    await measure('overview', () => ts.setVisibleLogicalRange({ from: 0, to: 20005 }));
    const bad = strokes.filter(stroke => stroke.color === '#00ffff' && !stroke.dashed).at(-1)?.points.at(-1);
    const lastControl = control.data().at(-1);
    check(bad && Math.hypot(bad[0] - ts.timeToCoordinate(lastControl.time), bad[1] - control.priceToCoordinate(lastControl.value)) > 1,
      'control reproduces inherited conflation distortion');
    const initial = ts.getVisibleLogicalRange();
    for (const width of [800, 500, 1400]) {
      const result = await measure('resize ' + width, () => { host.style.width = width + 'px'; });
      check(['from', 'to'].every(key => Math.abs(result.range[key] - initial[key]) < 1e-7), 'resize preserves fractional viewport');
      candleRects = 0; ts.applyOptions({ conflationThresholdFactor: 1 }); await settle();
      check(result.candleRects > 0 && result.candleRects === candleRects, 'resize refreshes candle aggregation before another update', { before: result.candleRects, after: candleRects });
    }
    for (const span of [10000, 5000, 20005]) await measure('zoom ' + span, () => ts.setVisibleLogicalRange({ from: 20005 - span, to: 20005 }));
    chart.priceScale('right').setVisibleRange({ from: 80, to: 150 });
    const manual = chart.priceScale('right').getVisibleRange();
    await measure('manual price range', () => { host.style.width = '700px'; host.style.height = '420px'; });
    check(JSON.stringify(chart.priceScale('right').getVisibleRange()) === JSON.stringify(manual), 'resize preserves manual price range');
    check(lines.every(item => item.options().conflationThresholdFactor === 0), 'centers and all band boundaries keep exact samples');
    overlay.detach();
    // Exercise actual patched library rows, rather than canonical debug copies.
    for (const projectionFirst of [true, false]) {
      let meta = null, signature = '';
      const controller = createSeriesSyncController({
        getCandleSeries: () => candle,
        getLastSeriesMeta: () => meta, setLastSeriesMeta: value => { meta = value; },
        getLastDataSignature: () => signature, setLastDataSignature: value => { signature = value; },
        applyThemeIfNeeded() {}, getTimeScale: () => ts,
      });
      let canonical = candles.slice(-5);
      controller.syncSeries({ candles: canonical, coin: 'BTC', timeframe: '5m' });
      for (let i = 0; i < 3; i++) {
        const next = { ...canonical.at(-1), t: canonical.at(-1).t + 300000 };
        if (projectionFirst) controller.updateSeries({ candle: next, candles: canonical, coin: 'BTC', timeframe: '5m', updateKind: 'projection', preserveCanonicalMeta: true });
        canonical = [...canonical.slice(1), next];
        controller.updateSeries({ candle: next, candles: canonical, coin: 'BTC', timeframe: '5m' });
        check(JSON.stringify(candle.data().map(row => row.time)) === JSON.stringify(canonical.map(row => row.t / 1000)),
          `native rows match canonical rollover (projection first: ${projectionFirst})`);
      }
    }
    // Recovery snapshots can trim the canonical head without a live append.
    // Remove the control's independent timeline to check actual candle times.
    chart.removeSeries(control);
    let snapshotMeta = null, snapshotSignature = '';
    const snapshotController = createSeriesSyncController({
      getCandleSeries: () => candle,
      getLastSeriesMeta: () => snapshotMeta, setLastSeriesMeta: value => { snapshotMeta = value; },
      getLastDataSignature: () => snapshotSignature, setLastDataSignature: value => { snapshotSignature = value; },
      applyThemeIfNeeded() {}, getTimeScale: () => ts,
    });
    const snapshotRows = candles.slice(-100);
    snapshotController.syncSeries({ candles: snapshotRows, coin: 'BTC', timeframe: '5m' });
    ts.setVisibleLogicalRange({ from: 20.25, to: 80.75 });
    await settle();
    const beforeSnapshotTimes = ts.getVisibleRange(), beforeSnapshotLogical = ts.getVisibleLogicalRange();
    const replacement = snapshotRows.slice(3).concat(Array.from({ length: 3 }, (_, i) => ({
      ...snapshotRows.at(-1), t: snapshotRows.at(-1).t + (i + 1) * 300000,
    })));
    snapshotController.syncSeries({ candles: replacement, coin: 'BTC', timeframe: '5m', force: true });
    await settle();
    const afterSnapshotTimes = ts.getVisibleRange(), afterSnapshotLogical = ts.getVisibleLogicalRange();
    check(JSON.stringify(beforeSnapshotTimes) === JSON.stringify(afterSnapshotTimes),
      'head-trimming recovery snapshot preserves inspected native timestamps', { beforeSnapshotTimes, afterSnapshotTimes });
    check(['from', 'to'].every(key => Math.abs(afterSnapshotLogical[key] - beforeSnapshotLogical[key] + 3) < 1e-7),
      'head-trimming recovery snapshot translates the fractional logical range');
    check(JSON.stringify(candle.data().map(row => row.time)) === JSON.stringify(replacement.map(row => row.t / 1000)),
      'head-trimming recovery snapshot keeps native rows equal to canonical rows');
    // Full recovery is one timestamp-anchored operation, including insertions
    // and chart-wide timelines contributed by another series.
    const viewportCases = [
      { name: 'insert before inspection', old: snapshotRows.filter((_, i) => i !== 10), next: snapshotRows, range: { from: 30.25, to: 60.75 } },
      { name: 'insert within inspection', old: snapshotRows.filter((_, i) => i !== 40), next: snapshotRows, range: { from: 20.25, to: 60.75 } },
      { name: 'prepend and trim', old: snapshotRows.slice(5), next: snapshotRows.slice(0, 95), range: { from: 20.25, to: 60.75 } },
      { name: 'off-data margins', old: snapshotRows.filter((_, i) => i !== 10), next: snapshotRows, range: { from: -2.25, to: 110.75 } },
      { name: 'independent overlay timeline', old: snapshotRows, next: snapshotRows.slice(3), range: { from: 20.25, to: 60.75 }, overlay: true },
    ];
    for (const scenario of viewportCases) {
      snapshotController.syncSeries({ candles: scenario.old, coin: 'BTC', timeframe: '5m', force: true });
      let extra;
      if (scenario.overlay) {
        extra = chart.addSeries(LineSeries, { lastValueVisible: false, priceLineVisible: false });
        extra.setData([0, 15, 25, 55].map(i => ({ time: snapshotRows[0].t / 1000 + i * 300 - 150, value: 100 })));
      }
      ts.setVisibleLogicalRange(scenario.range); await settle();
      const beforeTimes = ts.getVisibleRange(), beforeRange = ts.getVisibleLogicalRange();
      const anchors = { from: ts.timeToIndex(beforeTimes.from), to: ts.timeToIndex(beforeTimes.to) };
      snapshotController.syncSeries({ candles: scenario.next, coin: 'BTC', timeframe: '5m', force: true });
      await settle();
      const afterRange = ts.getVisibleLogicalRange();
      check(JSON.stringify(ts.getVisibleRange()) === JSON.stringify(beforeTimes),
        scenario.name + ': recovery preserves native inspected timestamps', { beforeTimes, afterTimes: ts.getVisibleRange() });
      check(['from', 'to'].every(edge => Math.abs(afterRange[edge] - (beforeRange[edge] + ts.timeToIndex(beforeTimes[edge]) - anchors[edge])) < 1e-7),
        scenario.name + ': recovery preserves fractional time anchors');
      check(JSON.stringify(candle.data().map(row => row.time)) === JSON.stringify(scenario.next.map(row => row.t / 1000)),
        scenario.name + ': native rows match canonical recovery');
      if (extra) chart.removeSeries(extra);
    }
    const formingStart = Date.UTC(2026, 9, 23, 12);
    const gapRows = [
      { t: formingStart - 60000, o: 99, h: 101, l: 98, c: 100, v: 1 },
      { t: formingStart, o: 110, h: 112, l: 109, c: 111, v: 1 },
    ];
    const forming = createLiveCandleProjectionController().project({ candles: gapRows, coin: 'BTC', timeframe: '1m', price: 111, now: formingStart + 1000 });
    candle.setData(gapRows.map(row => ({ time: row.t / 1000, open: row.o, high: row.h, low: row.l, close: row.c })));
    candle.update({ time: forming.t / 1000, open: forming.o, high: forming.h, low: forming.l, close: forming.c });
    check(candle.data().at(-1).open === 110 && candle.data().at(-1).low === 109, 'native forming candle preserves the exchange gap');
    return { dpr, checks };
  } finally {
    removeChart();
    for (const [key, method] of Object.entries(methods)) proto[key] = method;
    host.remove();
  }
}
