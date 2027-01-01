import { beforeEach, afterEach, expect, it, vi } from 'vitest';
import { createMispricingService } from '../mispricing-service.js';
beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());
it('starts only one polling loop and stops it', async () => {
 const apiGet = vi.fn().mockResolvedValue([]);
 const service = createMispricingService({apiGet});
 service.startMispricingPolling(); service.startMispricingPolling();
 await vi.advanceTimersByTimeAsync(15000);
 expect(apiGet).toHaveBeenCalledTimes(1);
 service.stopMispricingPolling();
 await vi.advanceTimersByTimeAsync(60000);
 expect(apiGet).toHaveBeenCalledTimes(1);
});
it('rejects delayed responses after stop and after a newer response', async () => {
 const pending = [];
 const apiGet = vi.fn(() => new Promise(resolve => pending.push(resolve)));
 const applyMispricing = vi.fn();
 const service = createMispricingService({apiGet,applyMispricing});
 const old = service.fetchMispricing();
 const next = service.fetchMispricing();
 pending[1]([{coin:'xyz:GOLD'}]); await next;
 pending[0]([{coin:'xyz:NVDA'}]); await old;
 expect(applyMispricing).toHaveBeenCalledTimes(1);
 const stopped = service.fetchMispricing(); service.stopMispricingPolling();
 pending[2]([{coin:'xyz:NVDA'}]); await stopped;
 expect(applyMispricing).toHaveBeenCalledTimes(1);
});
