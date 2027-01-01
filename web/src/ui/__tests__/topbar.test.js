/** @vitest-environment jsdom */
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../ticket-actions.js', () => ({ updateSummary: vi.fn() }));
vi.mock('../../utils/format.js', () => ({ fmtPrice: value => String(value) }));
vi.mock('../../state/strategy-host.js', () => ({ getPriceFeed: () => null }));

describe('live price display', () => {
  let frames;
  beforeEach(() => {
    vi.resetModules();
    vi.clearAllMocks();
    frames = [];
    globalThis.requestAnimationFrame = vi.fn(cb => { frames.push(cb); return frames.length; });
    document.body.innerHTML = '<span id="topPrice"></span><input id="priceInput">';
  });

  it('paints the newest tick on the next frame without waiting for a timer', async () => {
    const { AppState } = await import('../../state/store.js');
    const { updateTopBar } = await import('../topbar.js');
    const { updateSummary } = await import('../ticket-actions.js');
    AppState.trading.currentCoin = 'BTC';
    AppState.trading.currentPrice = 100;
    updateTopBar();
    AppState.trading.currentPrice = 101;
    updateTopBar();
    expect(frames).toHaveLength(1);
    frames.shift()();
    expect(document.getElementById('topPrice').textContent).toBe('101');
    expect(updateSummary).toHaveBeenCalledTimes(1);
    AppState.trading.currentPrice = 102;
    updateTopBar();
    frames.shift()();
    expect(document.getElementById('topPrice').textContent).toBe('102');
    updateTopBar();
    frames.shift()();
    expect(updateSummary).toHaveBeenCalledTimes(2);
  });

  it('an immediate coin switch invalidates the old queued price frame', async () => {
    const { AppState } = await import('../../state/store.js');
    const { updateTopBar } = await import('../topbar.js');
    const { updateSummary } = await import('../ticket-actions.js');
    AppState.trading.currentCoin = 'BTC';
    AppState.trading.currentPrice = 100;
    updateTopBar();
    AppState.trading.currentCoin = 'NEAR';
    AppState.trading.currentPrice = 5;
    updateTopBar({ force: true });
    expect(document.getElementById('topPrice').textContent).toBe('5');
    AppState.trading.currentPrice = 6;
    updateTopBar();
    frames[0]();
    updateTopBar();
    expect(frames).toHaveLength(2);
    frames[1]();
    expect(document.getElementById('topPrice').textContent).toBe('6');
    expect(updateSummary).toHaveBeenCalledTimes(2);
  });

  it('keeps the browser tab price live while the page is hidden', async () => {
    const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(true);
    const { AppState } = await import('../../state/store.js');
    const { updateTopBar } = await import('../topbar.js');
    const { updateSummary } = await import('../ticket-actions.js');
    AppState.trading.currentCoin = 'BTC';
    AppState.trading.currentPrice = 100;
    document.title = 'PEZ';

    updateTopBar();
    expect(document.title).toBe('BTC $100');
    expect(document.getElementById('topPrice').textContent).toBe('');
    expect(frames).toHaveLength(1);

    AppState.trading.currentPrice = 101;
    updateTopBar();
    expect(document.title).toBe('BTC $101');
    expect(frames).toHaveLength(1);
    expect(updateSummary).not.toHaveBeenCalled();

    hidden.mockReturnValue(false);
    frames.shift()();
    expect(document.getElementById('topPrice').textContent).toBe('101');
    expect(document.title).toBe('BTC $101');
    expect(updateSummary).toHaveBeenCalledTimes(1);
  });

  it('waits for the next frame to change the tab price while the page is visible', async () => {
    vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
    const { AppState } = await import('../../state/store.js');
    const { updateTopBar } = await import('../topbar.js');
    AppState.trading.currentCoin = 'ETH';
    AppState.trading.currentPrice = 200;
    document.title = 'PEZ';

    updateTopBar();
    expect(document.title).toBe('PEZ');
    frames.shift()();
    expect(document.title).toBe('ETH $200');
  });
});
