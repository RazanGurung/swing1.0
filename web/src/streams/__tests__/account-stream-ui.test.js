/** @vitest-environment jsdom */
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../state/connection-health.js', () => ({ getConnectionChromeState: vi.fn(), isTradingAllowed: vi.fn() }));
vi.mock('../../render/scheduler.js', () => ({ scheduleRender: vi.fn() }));
vi.mock('../../ui/account-ui.js', () => ({ updateBalanceDisplay: vi.fn(), updateSizeSliderMax: vi.fn() }));
vi.mock('../../ui/topbar.js', () => ({ syncPriceConsumers: vi.fn() }));
vi.mock('../../services/trading-service-twap.js', () => ({ renderTwapStatus: vi.fn() }));
vi.mock('../../ui/toast.js', () => ({ showToast: vi.fn() }));
vi.mock('../../render/fills.js', () => ({ renderFills: vi.fn() }));
vi.mock('../../services/runtime-compat.js', () => ({ applyBotStatusBridge: vi.fn() }));

describe('live connection display', () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    document.body.innerHTML = '<span id="statusDot"></span><span id="statusLabel"></span><span id="statusPill"></span><button id="placeBtn">Place Order</button><button id="buyBtn">Buy</button><button id="sellBtn">Sell</button>';
    const health = await import('../../state/connection-health.js');
    health.getConnectionChromeState.mockReturnValue({ tone: 'live', state: 'connected', label: 'LIVE' });
    health.isTradingAllowed.mockReturnValue(true);
  });

  it('does not mutate unchanged status chrome on every market message', async () => {
    const { updateConnectionStatusUI } = await import('../account-stream-ui.js');
    updateConnectionStatusUI();
    const observer = new MutationObserver(() => {});
    observer.observe(document.body, { subtree: true, attributes: true, childList: true, characterData: true });
    updateConnectionStatusUI();
    expect(observer.takeRecords()).toHaveLength(0);
    observer.disconnect();
  });

  it('locks and restores trading controls immediately when feed health changes', async () => {
    const { updateConnectionStatusUI } = await import('../account-stream-ui.js');
    const health = await import('../../state/connection-health.js');
    health.getConnectionChromeState.mockReturnValue({ tone: 'sync', state: 'reconnecting', label: 'SYNC' });
    health.isTradingAllowed.mockReturnValue(false);
    updateConnectionStatusUI();
    expect(document.getElementById('statusLabel').textContent).toBe('SYNC');
    expect(document.getElementById('placeBtn').textContent).toBe('Feed stale');
    expect(document.getElementById('buyBtn').disabled).toBe(true);
    health.getConnectionChromeState.mockReturnValue({ tone: 'live', state: 'connected', label: 'LIVE' });
    health.isTradingAllowed.mockReturnValue(true);
    updateConnectionStatusUI();
    expect(document.getElementById('statusLabel').textContent).toBe('LIVE');
    expect(document.getElementById('placeBtn').textContent).toBe('Place Order');
    expect(document.getElementById('buyBtn').disabled).toBe(false);
  });
});
