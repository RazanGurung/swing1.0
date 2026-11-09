import { afterEach, describe, expect, it, vi } from 'vitest';

const ok = () => ({ ok: true, status: 200, text: async () => '[]' });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe('background request cancellation', () => {
  it('removes an aborted queued request without waiting for network slots', async () => {
    vi.resetModules();
    const resolvers = [];
    const fetch = vi.fn(() => new Promise(resolve => resolvers.push(resolve)));
    vi.stubGlobal('fetch', fetch);
    const { chartCandlesPost } = await import('../api.js');
    const active = Array.from({ length: 3 }, () => chartCandlesPost({}, { background: true }));
    await Promise.resolve();
    expect(fetch).toHaveBeenCalledTimes(3);

    const controller = new AbortController();
    const cancelled = chartCandlesPost({}, { background: true, signal: controller.signal });
    const rejected = expect(cancelled).rejects.toMatchObject({ name: 'AbortError' });
    const survivor = chartCandlesPost({}, { background: true });
    controller.abort();
    await rejected;
    expect(fetch).toHaveBeenCalledTimes(3);

    resolvers[0](ok());
    await active[0];
    await Promise.resolve();
    expect(fetch).toHaveBeenCalledTimes(4);
    for (const resolve of resolvers.slice(1)) resolve(ok());
    await Promise.all([...active, survivor]);
  });

  it('releases a background slot immediately when aborted during retry backoff', async () => {
    vi.resetModules();
    vi.useFakeTimers();
    const fetch = vi.fn()
      .mockResolvedValueOnce({ ok: false, status: 502, text: async () => '{"error":"upstream HTTP 502"}' })
      .mockImplementation(async () => ok());
    vi.stubGlobal('fetch', fetch);
    const { chartCandlesPost } = await import('../api.js');
    const controller = new AbortController();
    const pending = chartCandlesPost({}, { background: true, signal: controller.signal });
    const rejected = expect(pending).rejects.toMatchObject({ name: 'AbortError' });
    await vi.advanceTimersByTimeAsync(0);
    expect(vi.getTimerCount()).toBe(1);
    controller.abort();
    await rejected;
    expect(vi.getTimerCount()).toBe(0);
    expect(fetch).toHaveBeenCalledTimes(1);
    await chartCandlesPost({}, { background: true });
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});
