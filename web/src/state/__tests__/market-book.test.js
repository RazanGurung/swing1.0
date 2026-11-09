import { describe, expect, it } from 'vitest';

describe('market book cache helpers', () => {
  it('caches and retrieves a book per coin', async () => {
    const { ingestBook, getCachedBook } = await import('../market-book.js');
    const marketState = {};
    const book = { bids: [{ px: 100, sz: 1 }], asks: [{ px: 101, sz: 2 }] };

    ingestBook(marketState, 'BTC', book);

    expect(getCachedBook(marketState, 'BTC')).toBe(book);
  });

  it('returns null for an uncached coin', async () => {
    const { getCachedBook } = await import('../market-book.js');
    const marketState = {};

    expect(getCachedBook(marketState, 'ETH')).toBeNull();
  });

  it('overwrites the cached entry for a coin on repeated ingest', async () => {
    const { ingestBook, getCachedBook } = await import('../market-book.js');
    const marketState = {};
    const first = { bids: [], asks: [] };
    const second = { bids: [{ px: 100, sz: 1 }], asks: [] };

    ingestBook(marketState, 'BTC', first);
    ingestBook(marketState, 'BTC', second);

    expect(getCachedBook(marketState, 'BTC')).toBe(second);
  });

  it('caches independently for multiple coins', async () => {
    const { ingestBook, getCachedBook } = await import('../market-book.js');
    const marketState = {};
    const btcBook = { bids: [], asks: [] };
    const ethBook = { bids: [{ px: 3000, sz: 5 }], asks: [] };

    ingestBook(marketState, 'BTC', btcBook);
    ingestBook(marketState, 'ETH', ethBook);

    expect(getCachedBook(marketState, 'BTC')).toBe(btcBook);
    expect(getCachedBook(marketState, 'ETH')).toBe(ethBook);
  });

  it('replaces the covered near-book region while retaining deeper snapshot levels', async () => {
    const { mergeLiveBook } = await import('../market-book.js');
    const state = {};
    const deep = { bids: [100, 99, 98, 97, 96, 95, 94].map(px => ({ px, sz: 1 })),
      asks: [101, 102, 103, 104, 105, 106, 107].map(px => ({ px, sz: 1 })) };
    mergeLiveBook(state, 'BTC', deep, { time: 1000, now: 1000 });
    const book = mergeLiveBook(state, 'BTC', {
      bids: [100, 98, 97, 96, 95].map(px => ({ px, sz: 2 })),
      asks: [102, 103, 104, 105, 106].map(px => ({ px, sz: 2 })),
    }, { kind: 'fast', time: 1500, now: 1500 });
    expect(book.bids.map(x => x.px)).toEqual([100, 98, 97, 96, 95, 94]);
    expect(book.asks.map(x => x.px)).toEqual([102, 103, 104, 105, 106, 107]);
    expect(book.bids[0].sz).toBe(2);
    expect(book.bids.at(-1).sz).toBe(1);
    expect(book.depthTime).toBe(1000);
  });

  it('late slow depth cannot overwrite fresher best quotes and removed better prices', async () => {
    const { mergeLiveBook } = await import('../market-book.js');
    const state = {};
    mergeLiveBook(state, 'BTC', { bids: [{ px: 99, sz: 8 }], asks: [{ px: 102, sz: 9 }] }, { kind: 'bbo', time: 2000, now: 2000 });
    const book = mergeLiveBook(state, 'BTC', {
      bids: [{ px: 100, sz: 1 }, { px: 99, sz: 1 }, { px: 98, sz: 1 }],
      asks: [{ px: 101, sz: 1 }, { px: 102, sz: 1 }, { px: 103, sz: 1 }],
    }, { kind: 'deep', time: 1500, now: 2100 });
    expect(book.bids).toEqual([{ px: 99, sz: 8 }, { px: 98, sz: 1 }]);
    expect(book.asks).toEqual([{ px: 102, sz: 9 }, { px: 103, sz: 1 }]);
    expect(book.time).toBe(2000);
  });

  it('rejects out-of-order snapshots within each feed and expires stalled deeper depth', async () => {
    const { mergeLiveBook, getCachedBook } = await import('../market-book.js');
    const state = {};
    const deep = { bids: [{ px: 100, sz: 1 }, { px: 99, sz: 1 }], asks: [{ px: 101, sz: 1 }, { px: 102, sz: 1 }] };
    mergeLiveBook(state, 'BTC', deep, { time: 1000, now: 1000 });
    expect(mergeLiveBook(state, 'BTC', deep, { time: 999, now: 1100 })).toBeNull();
    const fast = { bids: [{ px: 100, sz: 2 }], asks: [{ px: 101, sz: 2 }] };
    const book = mergeLiveBook(state, 'BTC', fast, { kind: 'fast', time: 12000, now: 12000 });
    expect(book.bids).toEqual(fast.bids);
    expect(book.depthTime).toBe(0);
    expect(getCachedBook(state, 'BTC')).toBe(book);
  });

  it('prunes all book sources when a coin leaves the subscribed set', async () => {
    const { mergeLiveBook } = await import('../market-book.js');
    const { pruneMarketCoinCaches } = await import('../market-trades.js');
    const state = {};
    mergeLiveBook(state, 'BTC', { bids: [{ px: 100, sz: 1 }], asks: [{ px: 101, sz: 1 }] });
    pruneMarketCoinCaches(state, ['ETH']);
    expect(state.bookFeedCache.size).toBe(0);
    expect(state.bookCache.size).toBe(0);
  });
});
