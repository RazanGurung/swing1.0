// User-curated markets, with an independent lazy cache and change subscribers.
import { createCoinListStore } from './coin-list-store.js';

const store = createCoinListStore('pez:watchlist');

export const getWatchlist = store.get;
export const isWatchlisted = store.has;
export const addToWatchlist = store.add;
export const removeFromWatchlist = store.remove;
export const subscribeWatchlist = store.subscribe;
