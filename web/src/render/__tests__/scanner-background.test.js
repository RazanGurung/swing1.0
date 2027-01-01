/** @vitest-environment jsdom */

import { afterEach, describe, expect, it, vi } from 'vitest';

afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllTimers();
  vi.useRealTimers();
});

describe('scanner background evaluation', () => {
  it.each(['background tab', 'hidden panel'])('evaluates with a %s while animation frames are suspended', async (mode) => {
    vi.resetModules();
    vi.useFakeTimers();
    const { AppState } = await import('../../state/store.js');
    const service = await import('../../services/scanner-service.js');
    const { renderScanner, scheduleScannerRender } = await import('../scanner.js');
    AppState.market.assetSnapshots = {};
    AppState.ui.scannerPanelVisible = true;
    document.body.innerHTML = '<div id="scannerList">existing cards</div>';
    const evaluate = vi.spyOn(service, 'evaluateMarketUniverse').mockReturnValue([]);
    renderScanner();
    evaluate.mockClear();
    document.getElementById('scannerList').textContent = 'existing cards';
    vi.spyOn(globalThis, 'requestAnimationFrame').mockImplementation(() => 1);
    vi.spyOn(document, 'visibilityState', 'get').mockReturnValue(mode === 'background tab' ? 'hidden' : 'visible');
    AppState.ui.scannerPanelVisible = mode !== 'hidden panel';

    for (let i = 0; i < 100; i++) scheduleScannerRender();
    await vi.advanceTimersByTimeAsync(1100);

    expect(evaluate).toHaveBeenCalledTimes(1);
    expect(document.getElementById('scannerList').textContent).toBe('existing cards');

    // Subsequent ticks must not stay locked behind the suspended frame.
    scheduleScannerRender();
    await vi.advanceTimersByTimeAsync(1100);
    expect(evaluate).toHaveBeenCalledTimes(2);
  });
});
