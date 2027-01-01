import { AppState } from './store.js';

let bookVersionState = 0;

export function setBookVersion(value) {
  bookVersionState = Number(value) || 0;
  return bookVersionState;
}

export function incrementBookVersion() {
  bookVersionState += 1;
  return bookVersionState;
}

export function getBookVersionValue() {
  return bookVersionState;
}

export function resetMarketRuntimeState() {
  AppState.market.book = { asks: [], bids: [] };
  AppState.market.candles = [];
}
