import { AppState } from '../state/store.js';
import { getEligibleWhalePosition } from '../state/market-trades.js';
import { normalizeWhalePositionGrowth } from '../services/whale-position-growth.js';
import { fmtVol } from '../utils/format.js';

const money = value => `$${fmtVol(value)}`;
const signedMoney = value => `${value < 0 ? '−' : '+'}${money(Math.abs(value))}`;
const quantity = value => Number(value).toLocaleString('en-US', { maximumFractionDigits: 8 });
const clock = ms => new Date(ms).toISOString().slice(11, 19);
const span = ms => ms < 60_000 ? `${Math.round(ms / 1000)}s` : `${(ms / 60_000).toFixed(1)}m`;

function node(tag, className, text) {
  const element = document.createElement(tag);
  element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function reading(section, label, value) {
  const row = node('div', 'scanner-detail-live-row');
  row.append(node('span', 'scanner-detail-live-label', label), node('span', 'scanner-detail-live-value', value));
  section.append(row);
  return row;
}

export function createWhaleWalletSample(sample, coin) {
  if (!sample) return null;
  const section = node('section', 'scanner-detail-live whale-wallet-sample');
  section.append(node('div', 'scanner-detail-section-head', 'SAMPLED WALLET EXPOSURE'));
  reading(section, 'Current holdings', sample.exposureWallets
    ? `Long ${money(sample.longExposureUsd)} · Short ${money(sample.shortExposureUsd)}` : 'Unavailable');
  reading(section, 'Exposure coverage', `${sample.exposureWallets}/${sample.wallets.length} wallets · ${sample.exposureStatus.toUpperCase()}`);
  if (sample.comparisonWallets) {
    reading(section, 'Adding / reducing', `Long ${sample.longAddingWallets}/${sample.longReducingWallets} · Short ${sample.shortAddingWallets}/${sample.shortReducingWallets}`)
      .title = 'Counts of wallets with at least $50K endpoint additions or reductions. Addresses need not be independent owners.';
    reading(section, 'Opened / closed / flipped', `${sample.openedWallets} / ${sample.closedWallets} / ${sample.flippedWallets}`);
    reading(section, 'Largest addition share', `Long ${Math.round(sample.longLargestShare * 100)}% · Short ${Math.round(sample.shortLargestShare * 100)}%`)
      .title = 'Largest qualifying addition divided by qualifying positive additions on that side. Zero means no qualifying additions.';
    reading(section, 'Net without largest add', `Long ${signedMoney(sample.longNetExLargestUsd)} · Short ${signedMoney(sample.shortNetExLargestUsd)}`);
    reading(section, 'Comparison spans', `${span(sample.minSpanMs)}–${span(sample.maxSpanMs)}`)
      .title = 'Actual first-to-latest observation spans; wallets can have different comparison periods.';
  }
  const details = node('details', 'whale-wallet-details');
  details.append(node('summary', '', `Inspect all ${sample.wallets.length} sampled wallets`));
  const list = node('div', 'whale-wallet-list');
  for (const row of sample.wallets) {
    const wallet = node('div', 'whale-wallet-row');
    const input = node('input', 'whale-wallet-address');
    input.type = 'text'; input.readOnly = true; input.value = row.wallet;
    input.dataset.walletAddress = row.wallet;
    input.setAttribute('aria-label', `Copy wallet address ${row.wallet}`);
    input.title = 'Select the address to copy';
    input.addEventListener('click', () => input.select());
    wallet.append(input);
    wallet.append(node('div', 'whale-wallet-size', row.comparisonEligible
      ? `${quantity(row.beforeSize)} → ${quantity(row.afterSize)} ${coin}`
      : row.exposureEligible ? `${quantity(row.afterSize)} ${coin} · first comparison warming` : row.status.toUpperCase()));
    if (row.exposureEligible) {
      wallet.append(node('div', 'whale-wallet-time', row.comparisonEligible
        ? `${clock(row.fromMs)} → ${clock(row.toMs)} UTC · ${span(row.toMs - row.fromMs)}`
        : `${clock(row.toMs)} UTC · current position`));
    }
    list.append(wallet);
  }
  details.append(list);
  section.append(details);
  return section;
}

export function renderWhaleWalletFeed(now = Date.now()) {
  const container = document.getElementById('whaleWalletFeed');
  if (!container) return;
  const events = new Map();
  for (const coin of AppState.market.whalePositionCache?.keys() || []) {
    const raw = getEligibleWhalePosition(AppState.market, coin, AppState.connection);
    const growth = normalizeWhalePositionGrowth(raw, now, coin);
    for (const event of growth?.sample?.events || []) events.set(event.id, event);
  }
  const rows = [...events.values()].sort((a, b) => b.toMs - a.toMs || a.id.localeCompare(b.id)).slice(0, 50);
  const signature = `${AppState.connection.marketState}:${JSON.stringify(rows)}`;
  if (container._walletSignature === signature) return;
  container._walletSignature = signature;
  if (!rows.length) {
    container.replaceChildren(node('div', 'empty-state', AppState.connection.marketState === 'connected'
      ? 'No observed ≥$50K wallet transitions in the last 10m' : 'Wallet feed reconnecting'));
    return;
  }
  const fragment = document.createDocumentFragment();
  for (const event of rows) {
    const row = node('div', 'whale-wallet-feed-row');
    row.dataset.eventId = event.id;
    row.dataset.coin = event.coin;
    row.title = `${event.wallet}\n${new Date(event.fromMs).toISOString()} → ${new Date(event.toMs).toISOString()}\nObserved between account snapshots; exact execution time and intervening activity are unknown.`;
    row.append(node('strong', '', `${event.coin} · ${event.kind.replaceAll('-', ' ').toUpperCase()}`),
      node('div', '', `Long ${signedMoney(event.longDeltaUsd)} · Short ${signedMoney(event.shortDeltaUsd)}`),
      node('div', 'whale-wallet-time', `${event.wallet.slice(0, 6)}…${event.wallet.slice(-4)} · ${clock(event.toMs)} UTC · ${span(event.toMs - event.fromMs)}`));
    fragment.append(row);
  }
  container.replaceChildren(fragment);
}
