import { describe, expect, it, vi } from 'vitest';
import { preserveChartViewport } from '../chart-viewport.js';

function timeline(initial, visible) {
  let times = initial, range = visible;
  const scale = {
    getVisibleLogicalRange: () => ({ ...range }),
    getVisibleRange: () => ({ from: times[Math.max(0, Math.min(times.length - 1, Math.floor(range.from)))], to: times[Math.max(0, Math.min(times.length - 1, Math.ceil(range.to)))] }),
    timeToIndex: time => { const i = times.indexOf(time); return i < 0 ? null : i; },
    setVisibleLogicalRange: vi.fn(next => { range = next; }),
  };
  return { scale, replace: next => { times = next; }, range: () => range };
}

describe('chart-wide timestamp viewport preservation', () => {
  it.each([
    { label: 'insert before the inspected window', old: [1, 3, 4, 5, 6], next: [1, 2, 3, 4, 5, 6], range: { from: 2.25, to: 3.75 }, expected: { from: 3.25, to: 4.75 } },
    { label: 'insert inside the window preserves both timestamp edges', old: [1, 2, 4, 5, 6], next: [1, 2, 3, 4, 5, 6], range: { from: 1.25, to: 3.75 }, expected: { from: 1.25, to: 4.75 } },
    { label: 'prepend and trim together', old: [2, 3, 4, 5, 6], next: [1, 2, 3, 4, 5], range: { from: 1.25, to: 2.75 }, expected: { from: 2.25, to: 3.75 } },
    { label: 'sparse head removal', old: [1, 10, 20, 40, 80], next: [20, 40, 80, 100], range: { from: 2.25, to: 3.75 }, expected: { from: 0.25, to: 1.75 } },
    { label: 'off-data margins', old: [2, 3, 4], next: [1, 2, 3, 4], range: { from: -2.25, to: 5.75 }, expected: { from: -1.25, to: 6.75 } },
    { label: 'one evicted edge follows the retained anchor', old: [1, 2, 3, 4], next: [3, 4, 5], range: { from: 0.25, to: 2.75 }, expected: { from: -1.75, to: 0.75 } },
  ])('$label', ({ old, next, range, expected }) => {
    const view = timeline(old, range);
    preserveChartViewport(view.scale, () => view.replace(next));
    expect(view.range()).toEqual(expected);
  });

  it('uses indices from the whole timeline including overlay-only timestamps', () => {
    const view = timeline([1, 2, 3, 4, 5, 6], { from: 2.25, to: 4.75 });
    preserveChartViewport(view.scale, () => view.replace([0, 1, 2, 3, 4, 5, 6]), {
      rows: [{ time: 1 }, { time: 3 }, { time: 5 }],
    });
    expect(view.range()).toEqual({ from: 3.25, to: 5.75 });
  });

  it('restores once across nested mutations', () => {
    const view = timeline([2, 3, 4, 5], { from: 1.25, to: 2.75 });
    preserveChartViewport(view.scale, () => {
      view.replace([1, 2, 3, 4, 5]);
      preserveChartViewport(view.scale, () => view.replace([0, 1, 2, 3, 4, 5]));
    });
    expect(view.range()).toEqual({ from: 3.25, to: 4.75 });
    expect(view.scale.setVisibleLogicalRange).toHaveBeenCalledTimes(1);
  });

  it('leaves the native fallback when the old timestamps no longer overlap', () => {
    const view = timeline([1, 2, 3], { from: 0.25, to: 1.75 });
    preserveChartViewport(view.scale, () => view.replace([10, 20, 30]));
    expect(view.scale.setVisibleLogicalRange).not.toHaveBeenCalled();
  });

  it('captures the latest user navigation for each deferred phase', () => {
    const view = timeline([1, 3, 4, 5, 6, 7], { from: 1.25, to: 2.75 });
    preserveChartViewport(view.scale, () => view.replace([1, 2, 3, 4, 5, 6, 7]));
    view.scale.setVisibleLogicalRange({ from: 4.25, to: 5.75 });
    preserveChartViewport(view.scale, () => view.replace([0, 1, 2, 3, 4, 5, 6, 7]));
    expect(view.range()).toEqual({ from: 5.25, to: 6.75 });
  });
});
