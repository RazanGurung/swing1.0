import { afterEach, describe, expect, it, vi } from 'vitest';
import { performance as timing, PerformanceObserver } from 'node:perf_hooks';
import { markUiPerformance } from '../performance.js';

afterEach(() => {
  delete globalThis.__PEZ_PERF_ENABLED__;
  timing.clearMarks('pez:retention-test');
  vi.unstubAllGlobals();
});

describe('UI timing retention', () => {
  it('does not allocate marks when diagnostics are disabled', () => {
    vi.stubGlobal('performance', timing);
    for (let index = 0; index < 1000; index++) markUiPerformance('retention-test', { index });
    expect(timing.getEntriesByName('pez:retention-test')).toHaveLength(0);
  });

  it('bounds retained marks while delivering every sample to observers', async () => {
    vi.stubGlobal('performance', timing);
    globalThis.__PEZ_PERF_ENABLED__ = true;
    const entries = await new Promise(resolve => {
      const observer = new PerformanceObserver(list => {
        observer.disconnect();
        resolve(list.getEntries());
      });
      observer.observe({ type: 'mark' });
      for (let index = 0; index < 1000; index++) markUiPerformance('retention-test', { index });
    });
    expect(entries).toHaveLength(1000);
    expect(timing.getEntriesByName('pez:retention-test')).toHaveLength(1);
    expect(timing.getEntriesByName('pez:retention-test')[0].detail).toEqual({ index: 999 });
  });
});
