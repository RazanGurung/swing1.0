// User-hidden markets. Keep the legacy storage fallback and explicit clear API.
import { createCoinListStore } from './coin-list-store.js';

const store = createCoinListStore('pez:hide-list', 'pez:hidelist');

export const getHideList = store.get;
export const isHideListed = store.has;
export const addToHideList = store.add;
export const removeFromHideList = store.remove;
export const clearHideList = store.clear;
export const subscribeHideList = store.subscribe;
