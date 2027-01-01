/** @vitest-environment jsdom */

import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../chart/chart-render.js', () => ({
  scheduleChartRender: vi.fn(),
}));

vi.mock('../../render/trades.js', () => ({
  renderLiquidations: vi.fn(),
  renderOrderFlow: vi.fn(),
}));

vi.mock('../../render/dom-ladder.js', () => ({
  renderDomLadder: vi.fn(),
}));

vi.mock('../../ui/ticket-actions.js', () => ({
  syncLimitAutoTrackState: vi.fn(),
}));
vi.mock('../../ui/controls.js', () => ({ refreshOpenWatchlistMetrics: vi.fn() }));

describe('market render runtime', () => {
  beforeEach(async () => {
    vi.resetModules();
    vi.clearAllMocks();
    global.requestAnimationFrame = (cb) => setTimeout(cb, 0);

    const { AppState } = await import('../../state/store.js');
    AppState.trading.currentCoin = 'BTC';
    AppState.trading.currentTimeframe = '1m';
    AppState.trading.currentOrderType = 'limit';
    AppState.ui.limitPriceEntryMode = 'auto';
    AppState.ui.userEditedPrice = false;
  });

  it('coalesces active trade panel rendering to one frame for the active coin', async () => {
    const callbacks = [];
    global.requestAnimationFrame = vi.fn((cb) => {
      callbacks.push(cb);
      return callbacks.length;
    });

    const runtime = await import('../market-render-runtime.js');
    const tradesRenderModule = await import('../../render/trades.js');

    runtime.scheduleActiveTradePanelsRender('BTC');
    runtime.scheduleActiveTradePanelsRender('BTC');

    expect(tradesRenderModule.renderOrderFlow).not.toHaveBeenCalled();

    callbacks.forEach((cb) => cb?.());

    expect(tradesRenderModule.renderOrderFlow).toHaveBeenCalledTimes(1);
  });

  it('does not schedule a full chart overlay repaint from book ticks', async () => {
    const callbacks = [];
    global.requestAnimationFrame = vi.fn(cb => { callbacks.push(cb); return callbacks.length; });
    const runtime = await import('../market-render-runtime.js');
    const chartRenderModule = await import('../../chart/chart-render.js');

    runtime.scheduleLiveDomLadderRender();
    runtime.scheduleLiveDomLadderRender();
    callbacks.forEach(cb => cb());

    // Live price line is owned by applyCurrentPrice; book frames must not
    // force drawChart on every L2 update.
    expect(chartRenderModule.scheduleChartRender).not.toHaveBeenCalled();
  });

  it('lets cancelPendingRenders suppress an already-scheduled Flow repaint', async () => {
    let scheduledCallback = null;
    global.requestAnimationFrame = vi.fn((cb) => {
      scheduledCallback = cb;
      return 1;
    });

    const runtime = await import('../market-render-runtime.js');
    const tradesRenderModule = await import('../../render/trades.js');

    runtime.scheduleActiveTradePanelsRender('BTC');
    runtime.cancelPendingRenders();
    scheduledCallback?.();

    expect(tradesRenderModule.renderOrderFlow).not.toHaveBeenCalled();
  });

  it('lets a new schedule after cancelPendingRenders paint on the next frame', async () => {
    const callbacks = [];
    global.requestAnimationFrame = vi.fn((cb) => {
      callbacks.push(cb);
      return callbacks.length;
    });

    const runtime = await import('../market-render-runtime.js');
    const tradesRenderModule = await import('../../render/trades.js');
    const ladderModule = await import('../../render/dom-ladder.js');

    runtime.scheduleActiveTradePanelsRender('BTC');
    runtime.cancelPendingRenders();
    runtime.scheduleActiveTradePanelsRender('BTC');
    callbacks.forEach((cb) => cb?.());

    expect(tradesRenderModule.renderOrderFlow).toHaveBeenCalledTimes(1);
    expect(ladderModule.renderDomLadder).toHaveBeenCalledTimes(1);
  });

  it('does not let a canceled callback release the newer frame during coin churn', async () => {
    const callbacks = [];
    global.requestAnimationFrame = vi.fn(cb => { callbacks.push(cb); return callbacks.length; });
    const runtime = await import('../market-render-runtime.js');
    const ladder = await import('../../render/dom-ladder.js');
    runtime.scheduleLiveDomLadderRender();
    runtime.cancelPendingRenders();
    runtime.scheduleLiveDomLadderRender();
    callbacks[0]();
    runtime.scheduleLiveDomLadderRender();
    expect(callbacks).toHaveLength(2);
    callbacks[1]();
    expect(ladder.renderDomLadder).toHaveBeenCalledTimes(1);
  });

  it('coalesces a book tick and a trade tick into one ladder paint', async () => {
    const callbacks = [];
    global.requestAnimationFrame = vi.fn((cb) => {
      callbacks.push(cb);
      return callbacks.length;
    });

    const runtime = await import('../market-render-runtime.js');
    const ladderModule = await import('../../render/dom-ladder.js');

    runtime.scheduleLiveDomLadderRender();
    runtime.scheduleActiveTradePanelsRender('BTC');
    callbacks.forEach((cb) => cb?.());

    expect(ladderModule.renderDomLadder).toHaveBeenCalledTimes(1);
  });

  it('paints the newest book first on the next frame during a burst of book and trade ticks', async () => {
    const callbacks = [];
    global.requestAnimationFrame = vi.fn(cb => { callbacks.push(cb); return callbacks.length; });
    const { AppState } = await import('../../state/store.js');
    const runtime = await import('../market-render-runtime.js');
    const ladder = await import('../../render/dom-ladder.js');
    const trades = await import('../../render/trades.js');
    let paintedBook = null;
    ladder.renderDomLadder.mockImplementationOnce(() => { paintedBook = AppState.market.book; });

    AppState.market.book = { bids: [{ px: 100, sz: 1 }], asks: [{ px: 101, sz: 2 }] };
    runtime.scheduleLiveDomLadderRender();
    runtime.scheduleActiveTradePanelsRender('BTC');
    const latestBook = { bids: [{ px: 100, sz: 9 }], asks: [{ px: 101, sz: 8 }] };
    AppState.market.book = latestBook;
    runtime.scheduleLiveDomLadderRender();

    expect(callbacks).toHaveLength(1);
    expect(ladder.renderDomLadder).not.toHaveBeenCalled();
    callbacks[0]();
    expect(paintedBook).toBe(latestBook);
    expect(ladder.renderDomLadder).toHaveBeenCalledTimes(1);
    expect(ladder.renderDomLadder.mock.invocationCallOrder[0]).toBeLessThan(trades.renderOrderFlow.mock.invocationCallOrder[0]);
  });

  it('keeps the newer watchlist frame coalesced when a canceled frame runs', async () => {
    document.body.innerHTML = '<div id="coinDropdown" data-open="true" data-category="watchlist"></div>';
    const callbacks = [];
    global.requestAnimationFrame = vi.fn(cb => { callbacks.push(cb); return callbacks.length; });
    const runtime = await import('../market-render-runtime.js');
    const controls = await import('../../ui/controls.js');
    runtime.scheduleWatchlistMetricsRender();
    runtime.cancelPendingRenders();
    runtime.scheduleWatchlistMetricsRender();
    await callbacks[0]();
    runtime.scheduleWatchlistMetricsRender();
    expect(callbacks).toHaveLength(2);
    await callbacks[1]();
    expect(controls.refreshOpenWatchlistMetrics).toHaveBeenCalledTimes(1);
  });

  it('refreshes limit preview tracking only for active 1m limit auto-track mode', async () => {
    const runtime = await import('../market-render-runtime.js');
    const tabsModule = await import('../../ui/ticket-actions.js');
    const chartRenderModule = await import('../../chart/chart-render.js');

    tabsModule.syncLimitAutoTrackState.mockReturnValue(true);

    runtime.refreshLimitPreviewTracking();

    expect(tabsModule.syncLimitAutoTrackState).toHaveBeenCalledWith({
      requestChartRefresh: false,
      syncUi: true,
    });
    expect(chartRenderModule.scheduleChartRender).toHaveBeenCalledTimes(1);
  });
});
