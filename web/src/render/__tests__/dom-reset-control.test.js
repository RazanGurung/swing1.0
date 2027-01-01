/** @vitest-environment jsdom */
import { afterEach, expect, it, vi } from 'vitest';

vi.mock('../../services/dom-flash-service.js', () => ({ refreshDomFlashCalibration: vi.fn() }));
afterEach(() => vi.doUnmock('../../services/dom-profile-service.js'));

it.each(['daily', 'manual'])('captures the chosen %s reset mode before asynchronous module dispatch', async mode => {
  vi.resetModules();
  const refreshDomResetPolicy = vi.fn(), setDomResetMode = vi.fn();
  vi.doMock('../../services/dom-profile-service.js', () => ({ refreshDomResetPolicy, setDomResetMode }));
  document.body.innerHTML = '<select id="domProfileResetMode"><option value="weekly">Weekly</option><option value="daily">Daily</option><option value="manual">Manual</option></select><div id="domLadderList"></div>';
  const { AppState } = await import('../../state/store.js');
  AppState.trading.currentCoin = 'BTC';
  AppState.market.book = { bids: [{ px: 100, sz: 1 }], asks: [{ px: 101, sz: 1 }] };
  const { renderDomLadder, noteDomBookCoin } = await import('../dom-ladder.js');
  noteDomBookCoin('BTC'); renderDomLadder();
  await vi.waitFor(() => expect(refreshDomResetPolicy).toHaveBeenCalledOnce());
  const control = document.getElementById('domProfileResetMode');
  control.value = mode;
  control.dispatchEvent(new Event('change'));
  // A received profile can repaint the current policy before import resolves.
  control.value = 'weekly';
  await vi.waitFor(() => expect(setDomResetMode).toHaveBeenCalledWith(mode));
});
