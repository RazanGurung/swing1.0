/** Click-controlled detail for scanner opportunities. Factor readings are
 * individual 0–100 inputs, not additive contributions to the final score. */
import { ARCHETYPES, SIGNAL_STAGES, FUNDING_STRESS_DISPLAY_MIN_SCORE, computeScannerRankingQuality, describeVwapLevel } from '../services/scanner-service.js';
import { getIntensityGradientColor } from './scanner-colors.js';
import { fmtPrice, fmtVol } from '../utils/format.js';
import { createWhaleWalletSample } from './whale-wallets.js';

const FACTORS = [
  ['Price extension', 'extScore'],
  ['Liquidations', 'liqScore'],
  ['Volume', 'volScore'],
  ['Funding stress', 'fundScore'],
  ['VWAP', 'vwapScore'],
  ['Volume profile', 'vpScore'],
  ['Liquidity pools', 'poolScore'],
  ['CVD', 'cvdScore'],
  ['Large trades', 'whaleScore'],
  ['News', 'newsScore'],
  ['HL session gap', 'mispricingScore'],
];

let activeRoot = null;
let detailCard = null;
let detailBody = null;

const money = value => `$${fmtVol(value)}`;
const price = (value, coin) => `$${fmtPrice(value, coin)}`;
const pct = (value, digits = 1) => `${value >= 0 ? '+' : ''}${Number(value).toFixed(digits)}%`;

function factorSubgroups(opp, key) {
  const ind = opp.activeIndicators || {};
  const add = (rows, label, value) => {
    if (value !== null && value !== undefined && value !== '') rows.push({ label, value: String(value) });
  };
  const rows = [];
  const profile = vp => {
    const poc = Number(vp?.pocPrice ?? vp?.poc);
    const vah = Number(vp?.vahPrice ?? vp?.vah);
    const val = Number(vp?.valPrice ?? vp?.val);
    return poc > 0 && vah >= poc && val > 0 && poc >= val
      ? `VAH ${price(vah, opp.coin)} · POC ${price(poc, opp.coin)} · VAL ${price(val, opp.coin)}` : null;
  };
  switch (key) {
    case 'extScore':
      if (Number.isFinite(opp.change24h)) add(rows, '24h move', pct(opp.change24h, 2));
      if (Number.isFinite(opp.rangePercentile)) add(rows, 'Stored range', `${opp.rangePercentile.toFixed(0)}% from low`);
      break;
    case 'liqScore':
      if (opp.liqData?.val3m > 0) add(rows, '3m burst', money(opp.liqData.val3m));
      if (opp.liqData?.val15m > 0) add(rows, '15m liquidated', money(opp.liqData.val15m));
      if (opp.liqData?.dominantSide && opp.liqData.dominantSide !== 'none') add(rows, 'Dominant side', opp.liqData.dominantSide);
      break;
    case 'volScore':
      if (opp.dayNtlVlm > 0) add(rows, '24h volume', money(opp.dayNtlVlm));
      if (opp.oi > 0) add(rows, 'Open interest', money(opp.oi));
      if (opp.dayNtlVlm > 0 && opp.oi > 0) add(rows, 'Turnover / OI', `${(opp.dayNtlVlm / opp.oi).toFixed(2)}×`);
      break;
    case 'fundScore':
      if (Number.isFinite(opp.funding)) add(rows, 'Predicted funding', `${pct(opp.funding, 4)} / hour`);
      break;
    case 'vwapScore': {
      for (const [label, value, distance] of [
        ['Quarterly AVWAP', ind.avwapQuarter, ind.distToAvwapQuarterPct],
        ['Monthly AVWAP', ind.avwapMonth, ind.distToAvwapMonthPct],
        ['Yearly AVWAP', ind.avwapYear, ind.distToAvwapYearPct],
        ['Weekly AVWAP', ind.avwapWeek, ind.distToAvwapWeekPct],
        ['Anchor High VWAP', ind.avwapHigh, ind.distToAvwapHighPct],
        ['Anchor Low VWAP', ind.avwapLow, ind.distToAvwapLowPct],
        ['30D rolling VWAP', ind.vwap30d, ind.distTo30dPct],
        ['7D rolling VWAP', ind.vwap7d, ind.distTo7dPct],
        ['90D rolling VWAP', ind.vwap90d, ind.distTo90dPct],
      ]) {
        if (Number(value) > 0) add(rows, label,
          `${price(value, opp.coin)}${Number.isFinite(distance) ? ` · price ${pct(distance)} (${distance >= 0 ? 'above' : 'below'})` : ''}`);
      }
      if (Number(ind.vwap30d) > 0 && Number(ind.sigma30d) > 0) {
        const sig = Number(ind.sigma30d);
        const sigPct = Number(ind.sigma30dPct) || ((sig / Number(ind.vwap30d)) * 100);
        const v30 = Number(ind.vwap30d);
        add(rows, '30D volatility (σ)', `${price(sig, opp.coin)}${Number.isFinite(sigPct) ? ` · ±${sigPct.toFixed(1)}%` : ''}`);
        add(rows, '30D bands (±1σ)', `${price(v30 - sig, opp.coin)} – ${price(v30 + sig, opp.coin)}`);
        add(rows, '30D extreme (±2σ)', `${price(v30 - 2 * sig, opp.coin)} – ${price(v30 + 2 * sig, opp.coin)}`);
      }
      if (!rows.length && opp.vwapMetrics?.vwap > 0) {
        const dist = opp.vwapMetrics.distPct;
        add(rows, '24h price baseline', `${price(opp.vwapMetrics.vwap, opp.coin)}${Number.isFinite(dist) ? ` · price ${pct(dist)} (${dist >= 0 ? 'above' : 'below'} 24h baseline)` : ''}`);
      }
      break;
    }
    case 'vpScore': {
      const monthly = profile(ind.monthlyVp);
      const quarterly = profile(ind.quarterlyVp);
      if (monthly) add(rows, 'Monthly profile · scored', monthly);
      if (quarterly) add(rows, monthly ? 'Quarterly profile · context' : 'Quarterly profile · scored', quarterly);
      const isPriceDiscovery = opp.archetype === ARCHETYPES.BREAKOUT_LONG
        || (Number(ind.monthlyVp?.vahPrice ?? ind.monthlyVp?.vah) > 0 && opp.currentPx > Number(ind.monthlyVp?.vahPrice ?? ind.monthlyVp?.vah));
      if (isPriceDiscovery) {
        add(rows, 'Profile regime', 'Price discovery · Value area expansion');
      }
      if (!rows.length && opp.vpData?.poc > 0) add(rows, 'Volume profile', profile(opp.vpData));
      break;
    }
    case 'poolScore':
      if (opp.poolData?.overheadNotional > 0) add(rows, 'Short stops overhead', money(opp.poolData.overheadNotional));
      if (opp.poolData?.downsideNotional > 0) add(rows, 'Long stops below', money(opp.poolData.downsideNotional));
      if (opp.poolData?.isSweepReversal && opp.poolData.sweepNotional > 0) {
        add(rows, 'Recent sweep', `${money(opp.poolData.sweepNotional)} at ${price(opp.poolData.sweepPrice, opp.coin)}`);
      }
      if (!rows.length && Number.isFinite(opp.poolData?.nearestDistPct)) {
        add(rows, 'Nearest cluster', `${pct(opp.poolData.nearestDistPct)} from price`);
      }
      break;
    case 'cvdScore': {
      if (opp.setupEvidence?.conflicts?.some(conflict => conflict.includes('CVD') || conflict.includes('cvd'))) {
        add(rows, 'Direction', `Mixed for ${opp.setupDirection} setup`);
      }
      if (Number.isFinite(opp.cvdData?.cvdValue)) add(rows, '90D CVD oscillator', `${opp.cvdData.cvdValue >= 0 ? '+' : ''}${opp.cvdData.cvdValue.toFixed(3)}`);
      if (opp.cvdData?.isConfluenceCounterLong) add(rows, 'Counter Confluence', 'Late-week bull divergence + extreme discount floor');
      else if (opp.cvdData?.isConfluenceCounterShort) add(rows, 'Counter Confluence', 'Late-week bear divergence + extreme premium ceiling');
      else if (opp.cvdData?.isExtremeFloor) add(rows, 'Extreme level', '90D extreme lower price floor (discount)');
      else if (opp.cvdData?.isExtremeCeiling) add(rows, 'Extreme level', '90D extreme upper price ceiling (premium)');
      const w = opp.cvdData?.weeklyCvd;
      if (w) {
        const currVal = Number(w.currCvd ?? w.currentCvd);
        const prevVal = Number(w.prevCvd ?? w.previousCvd);
        if (Number.isFinite(currVal) && Number.isFinite(prevVal)) {
          add(rows, 'Weekly CVD', `${currVal >= 0 ? '+' : ''}${fmtVol(currVal)} · prev ${prevVal >= 0 ? '+' : ''}${fmtVol(prevVal)}`);
        }
        if (Number.isFinite(w.priceChangeWowPct)) {
          add(rows, 'WoW price move', pct(w.priceChangeWowPct, 2));
        }
        if (w.isBullDiv) {
          add(rows, 'Weekly divergence', 'Weekly bull divergence candidate');
        } else if (w.isBearDiv) {
          add(rows, 'Weekly divergence', 'Weekly bear divergence candidate');
        } else if (w.trend && w.trend !== 'neutral') {
          add(rows, 'Weekly trend', `${w.trend === 'bullish' ? 'Bullish' : 'Bearish'} aligned`);
        }
      }
      if (opp.cvdData?.isBullishDiv || opp.cvdData?.isBearishDiv) {
        if (!w?.isBullDiv && !w?.isBearDiv) {
          const isAligned = (opp.setupDirection === 'long' && opp.cvdData.isBullishDiv)
            || (opp.setupDirection === 'short' && opp.cvdData.isBearishDiv);
          if (isAligned || opp.setupDirection === 'neutral') {
            add(rows, '90D osc. vs 24h price', opp.cvdData.isBullishDiv
              ? (opp.change24h <= -0.2 ? 'Bullish reversal candidate' : 'Bullish follow-through candidate')
              : 'Bearish reversal candidate');
          }
        }
      }
      break;
    }
    case 'whaleScore':
      if (opp.setupEvidence?.conflicts?.includes('opposing whale flow')) {
        add(rows, 'Direction', `Opposes ${opp.setupDirection} setup`);
      }
      if (opp.whaleData?.totalWhale > 0) add(rows, 'Large-trade flow', `${money(opp.whaleData.totalWhale)} · ${opp.whaleData.flowSide}`);
      if (opp.whaleData?.totalWhale > 0 && Number.isFinite(opp.whaleData.whaleBuy) && Number.isFinite(opp.whaleData.whaleSell)) {
        add(rows, 'Large buys / sells', `${money(opp.whaleData.whaleBuy)} / ${money(opp.whaleData.whaleSell)}`);
      }
      if (opp.whaleData?.hasWhaleMarker && ind.lastWhaleMarker?.price > 0) {
        add(rows, 'Latest large print', `${opp.whaleData.markerSide} at ${price(ind.lastWhaleMarker.price, opp.coin)}`);
      }
      break;
    case 'newsScore':
      if (opp.newsData?.count > 0) add(rows, 'Relevant stories', `${opp.newsData.count} · ${opp.newsData.dominantSentiment}`);
      if (opp.newsData?.latestTitle) add(rows, 'Latest catalyst', opp.newsData.latestTitle);
      if (opp.newsData?.appliedAdjustment) add(rows, 'Direction adjustment', `${opp.newsData.appliedAdjustment > 0 ? '+' : ''}${opp.newsData.appliedAdjustment} intensity`);
      break;
    case 'mispricingScore':
      if (Number.isFinite(opp.mispricingDeviation)) add(rows, 'Versus HL session close', pct(opp.mispricingDeviation, 2));
      break;
    default:
      break;
  }
  return rows;
}

function liveSignals(opp) {
  const flow = opp.whaleData?.generalFlow;
  const growth = opp.whaleData?.positionGrowth;
  const hasFlow = Number(flow?.buyVol) > 0 || Number(flow?.sellVol) > 0;
  if (!hasFlow && !opp.copilotSignal && !opp.jevSignal && !growth) return null;

  const section = element('section', 'scanner-detail-live');
  section.append(element('div', 'scanner-detail-section-head', 'LIVE SIGNALS'));
  if (growth) {
    const row = element('div', 'scanner-detail-live-row');
    const coverage = `${growth.verifiedWallets}/${growth.sampledWallets} sampled wallets`;
    const text = growth.isEligible
      ? `${growth.longAddedUsd > 0 ? `LONG +${money(growth.longAddedUsd)} (${growth.longAddingWallets})` : ''}${growth.longAddedUsd > 0 && growth.shortAddedUsd > 0 ? ' · ' : ''}${growth.shortAddedUsd > 0 ? `SHORT +${money(growth.shortAddedUsd)} (${growth.shortAddingWallets})` : ''}${growth.longAddedUsd === 0 && growth.shortAddedUsd === 0 ? 'No ≥$50K wallet additions observed' : ''} · ${coverage} · ${Math.round(growth.ageMs / 1000)}s old`
      : `${growth.status.toUpperCase()} · ${coverage}`;
    row.append(element('span', 'scanner-detail-live-label', 'Sampled wallet positions'),
      element('span', 'scanner-detail-live-value', text));
    row.title = 'Signed position quantity compared over up to 10 minutes. USD additions use the same price for both snapshots. This sample does not reveal hedges on other venues or establish a future move.';
    section.append(row);
    if (growth.isEligible) {
      const net = element('div', 'scanner-detail-live-row');
      const signedMoney = value => `${value < 0 ? '−' : '+'}${money(Math.abs(value))}`;
      const hasSetupDir = opp.setupDirection === 'long' || opp.setupDirection === 'short';
      const hasGrowthDir = growth.direction === 'long' || growth.direction === 'short';
      const netContext = growth.direction === 'none'
        ? ' · No qualifying net side growth'
        : (hasSetupDir && hasGrowthDir
          ? ` · ${growth.direction === opp.setupDirection ? 'aligns with' : 'opposes'} ${opp.setupDirection.toUpperCase()}`
          : '');
      net.append(element('span', 'scanner-detail-live-label', 'Net sampled size change'),
        element('span', 'scanner-detail-live-value', `Long ${signedMoney(growth.longNetUsd)} · Short ${signedMoney(growth.shortNetUsd)}${netContext}`));
      net.title = 'Additions minus reductions across the eligible sample, including changes below the $50K per-wallet display threshold. Short reductions are not long additions. Direction requires a ≥$50K wallet addition and ≥$50K net side growth. Comparison periods can differ between wallets.';
      section.append(net);
      for (const change of growth.changes || []) {
        const wallet = element('div', 'scanner-detail-live-row');
        const quantity = value => Number(value).toLocaleString('en-US', { maximumFractionDigits: 8 });
        wallet.append(element('span', 'scanner-detail-live-label', `${change.wallet.slice(0, 6)}…${change.wallet.slice(-4)} · signed size`),
          element('span', 'scanner-detail-live-value', `${quantity(change.beforeSize)} → ${quantity(change.afterSize)} ${opp.displayCoin || opp.coin}`));
        wallet.title = `${change.wallet} · ${new Date(change.fromMs).toISOString()} → ${new Date(change.toMs).toISOString()}. Positive size is long; negative size is short.`;
        section.append(wallet);
      }
    }
    if (growth.isEligible && (growth.longReducedUsd > 0 || growth.shortReducedUsd > 0)) {
      const reduced = element('div', 'scanner-detail-live-row');
      reduced.append(element('span', 'scanner-detail-live-label', 'Position reductions'),
        element('span', 'scanner-detail-live-value', `Long −${money(growth.longReducedUsd)} · Short −${money(growth.shortReducedUsd)}`));
      section.append(reduced);
    }
  }

  if (hasFlow) {
    const spanMs = Number(flow.newestTimeMs) - Number(flow.oldestTimeMs);
    const sample = flow.sampleCount > 0
      ? `${Math.round(flow.sampleCount)} trades${flow.oldestTimeMs > 0 && spanMs >= 0
        ? ` / ${spanMs < 60_000 ? `${Math.round(spanMs / 1000)}s` : `${(spanMs / 60_000).toFixed(1)}m`}` : ''}`
      : '';
    const opposes = (opp.setupDirection === 'long' && flow.side === 'sellers')
      || (opp.setupDirection === 'short' && flow.side === 'buyers');
    const row = element('div', 'scanner-detail-live-row');
    row.append(element('span', 'scanner-detail-live-label', 'All taker flow · context'),
      element('span', 'scanner-detail-live-value', `Buy ${money(flow.buyVol)} · Sell ${money(flow.sellVol)} · ${flow.side}${sample ? ` · ${sample}` : ''}${opposes ? ` · opposes ${opp.setupDirection.toUpperCase()}` : ''}`));
    section.append(row);
  }
  const activeSig = opp.copilotSignal || opp.jevSignal;
  if (activeSig) {
    const signal = activeSig;
    const action = opp.isToxicHalted ? 'Toxic halt' : String(signal.action || 'HOLD').toUpperCase();
    const conviction = Number(signal.conviction);
    const convictionText = !opp.isToxicHalted && Number.isFinite(conviction)
      ? ` · ${Math.round(Math.max(0, Math.min(1, conviction)) * 100)}% conviction` : '';
    const adjustment = Number(opp.copilotAdjustment ?? opp.jevAdjustment) || 0;
    const scoreText = adjustment
      ? `${adjustment > 0 ? '+' : ''}${adjustment} intensity` : 'no score change';
    const row = element('div', 'scanner-detail-live-row');
    row.append(element('span', 'scanner-detail-live-label', 'Copilot · score adjustment'),
      element('span', 'scanner-detail-live-value', `${action}${convictionText} · ${scoreText}`));
    section.append(row);
  }
  return section;
}

function element(tag, className, value) {
  const node = document.createElement(tag);
  node.className = className;
  if (value !== undefined) node.textContent = value;
  return node;
}

function playSummary(opp) {
  const long = opp.setupDirection === 'long';
  const riskOnly = opp.setupEvidence?.kind === 'funding-pressure';
  const ind = opp.activeIndicators || {};
  const coin = opp.coin || '';
  const refLevel = opp.supportResistanceLevel;
  const vwapInfo = refLevel ? describeVwapLevel(refLevel, ind, coin) : null;
  const levelPriceStr = refLevel ? ` ($${fmtPrice(refLevel, coin)})` : '';

  switch (opp.archetype) {
    case ARCHETYPES.BOTTOM_REV: return 'Watch for a sustained rebound from the lower range.';
    case ARCHETYPES.RECOVERY_RALLY: return 'Watch for continuation after the lower-range recovery; the move is already extended.';
    case ARCHETYPES.TOP_PULLBACK: return 'Watch for downside follow-through from the upper-range pullback; a level break is unconfirmed.';
    case ARCHETYPES.TOP_BREAKDOWN: {
      const v30 = ind.vwap30d ? ` ($${fmtPrice(ind.vwap30d, coin)})` : '';
      return `Watch for sustained trading below 30D rolling VWAP${v30} and profile references.`;
    }
    case ARCHETYPES.CLIMAX_TOP: {
      const target = ind.vwap7d
        ? `retest of 7D rolling VWAP ($${fmtPrice(ind.vwap7d, coin)})`
        : ind.vwap30d
        ? `retest of 30D rolling VWAP ($${fmtPrice(ind.vwap30d, coin)})`
        : opp.vwapMetrics?.vwap
        ? `retest of 24h baseline VWAP ($${fmtPrice(opp.vwapMetrics.vwap, coin)})`
        : 'a VWAP retest';
      return `Watch for upside exhaustion, a fade, or ${target}.`;
    }
    case ARCHETYPES.CLIMAX_BOTTOM: return 'Watch for selling exhaustion and a rebound; reversal is unconfirmed.';
    case ARCHETYPES.VWAP_RESIST: {
      const name = vwapInfo ? vwapInfo.name : 'VWAP';
      return `Watch for rejection at ${name} resistance${levelPriceStr} or a confirmed reclaim.`;
    }
    case ARCHETYPES.VWAP_SUPPORT: {
      const name = vwapInfo ? vwapInfo.name : 'VWAP';
      return `Watch for a hold and bounce at ${name} support${levelPriceStr}.`;
    }
    case ARCHETYPES.BREAKOUT_LONG: {
      const name = vwapInfo ? vwapInfo.name : 'the breakout reference';
      return `Watch for a sustained hold above ${name}${levelPriceStr}.`;
    }
    case ARCHETYPES.BREAKDOWN_SHORT: {
      const name = vwapInfo ? vwapInfo.name : 'the breakdown reference';
      return `Watch for sustained trading below ${name}${levelPriceStr}.`;
    }
    case ARCHETYPES.MOMENTUM_LONG: return 'Watch for upside continuation while momentum holds.';
    case ARCHETYPES.MOMENTUM_SHORT: return 'Watch for downside continuation while downward momentum holds.';
    case ARCHETYPES.LIQ_FLUSH: return 'Watch for liquidation exhaustion before a possible rebound.';
    case ARCHETYPES.SHORT_SQUEEZE: return riskOnly
      ? 'Short squeeze risk from positioning; a qualifying liquidation burst has not confirmed it.'
      : 'Watch for continued upside after shorts were liquidated.';
    case ARCHETYPES.LONG_SQUEEZE: return riskOnly
      ? 'Long squeeze risk from positioning; a qualifying liquidation burst has not confirmed it.'
      : 'Watch for continued downside after longs were liquidated.';
    case ARCHETYPES.VOL_SPIKE: return 'Elevated turnover; a historical volume spike is not measured. Watch for directional follow-through.';
    case ARCHETYPES.EXTENDED: return 'Watch for consolidation or mean reversion after the extended move.';
    case ARCHETYPES.MISPRICING_ARB: return 'Watch the gap versus this Hyperliquid instrument’s session close; this is not measured cash-market basis or an executable arbitrage quote.';
    case ARCHETYPES.ABSORPTION_LONG: return 'Watch for buyer follow-through after possible sell-print absorption.';
    case ARCHETYPES.ABSORPTION_SHORT: return 'Watch for seller follow-through after possible buy-print absorption.';
    case ARCHETYPES.CVD_LONG: return opp.cvdData?.isWeeklyBullDiv
      ? 'Watch for buyer follow-through after a weekly CVD divergence candidate.'
      : opp.change24h <= -0.2
        ? 'Watch for buyer follow-through after an OHLCV oscillator reversal candidate.'
        : 'Watch for upside follow-through after a positive OHLCV oscillator reading.';
    case ARCHETYPES.CVD_SHORT: return opp.cvdData?.isWeeklyBearDiv
      ? 'Watch for rejection after a weekly CVD divergence candidate.'
      : 'Watch for rejection after an OHLCV oscillator reversal candidate.';
    case ARCHETYPES.LIQ_MAGNET: return 'Watch for a move toward the nearby liquidation pool.';
    case ARCHETYPES.LIQ_SWEEP_REV: return `Watch for price to hold ${long ? 'above' : 'below'} the swept level and continue ${long ? 'higher' : 'lower'}.`;
    case ARCHETYPES.VP_VAH_BREAK: return 'Watch for a sustained hold above Value Area High.';
    case ARCHETYPES.VP_VAL_BREAK: return 'Watch for a sustained hold below Value Area Low.';
    case ARCHETYPES.VP_RANGE_FADE: return `Watch for ${long ? 'support at VAL' : 'rejection at VAH'} and a move toward POC.`;
    case ARCHETYPES.VOL_SQUEEZE: return 'Watch for a confirmed break from compression; direction is open.';
    case ARCHETYPES.HIGH_TURNOVER: return 'Watch for a directional move; volatility contraction is unconfirmed.';
    case ARCHETYPES.WHALE_ACCUMULATION: return 'Watch for follow-through after large public-trade buying.';
    case ARCHETYPES.WHALE_DISTRIBUTION: return 'Watch for follow-through after large public-trade selling.';
    default: return 'No clear directional play yet; monitor for a stronger catalyst.';
  }
}

function ensureCard() {
  if (detailCard?.isConnected) return detailCard;
  detailCard = element('div', 'scanner-detail-card');
  detailCard.id = 'scannerDetailCard';
  detailCard.setAttribute('role', 'dialog');
  detailCard.setAttribute('aria-label', 'Scanner opportunity details');
  detailCard.hidden = true;
  const controls = element('div', 'scanner-detail-controls');
  const close = element('button', 'scanner-detail-close', '×');
  close.type = 'button';
  close.setAttribute('aria-label', 'Close scanner details');
  close.addEventListener('click', () => {
    activeRoot?.focus();
    hideScannerDetail();
  });
  controls.append(close);
  detailBody = element('div', 'scanner-detail-body');
  detailCard.append(controls, detailBody);
  detailCard.addEventListener('keydown', event => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      activeRoot?.focus();
      hideScannerDetail();
    }
  });
  document.body.appendChild(detailCard);
  return detailCard;
}

function positionCard(root) {
  if (!detailCard || detailCard.hidden) return;
  const anchor = root.getBoundingClientRect();
  const width = detailCard.getBoundingClientRect().width || 380;
  const height = detailCard.getBoundingClientRect().height || 390;
  const viewportWidth = window.innerWidth || document.documentElement.clientWidth;
  const viewportHeight = window.innerHeight || document.documentElement.clientHeight;
  const left = anchor.left - width - 10 >= 8
    ? anchor.left - width - 10
    : anchor.right + width + 10 <= viewportWidth - 8
      ? anchor.right + 10
      : Math.max(8, Math.min(viewportWidth - width - 8, anchor.left));
  const top = Math.max(8, Math.min(anchor.top, viewportHeight - height - 8));
  detailCard.style.left = `${left}px`;
  detailCard.style.top = `${top}px`;
}

function renderCard(opp, { preserveScroll = false } = {}) {
  const card = ensureCard();
  const previousScroll = card.scrollTop;
  const walletsOpen = preserveScroll && card.querySelector('.whale-wallet-details')?.open;
  const focusedWallet = preserveScroll && card.contains(document.activeElement) ? document.activeElement?.dataset.walletAddress : null;
  const summaryFocused = preserveScroll && document.activeElement === card.querySelector('.whale-wallet-details > summary');
  const selection = focusedWallet ? [document.activeElement.selectionStart, document.activeElement.selectionEnd] : null;
  const direction = ['long', 'short'].includes(opp.setupDirection) ? opp.setupDirection : 'neutral';
  const watch = computeScannerRankingQuality(opp).status === 'watch'
    || direction === 'neutral' || opp.setupEvidence?.hasConflict || opp.setupEvidence?.presentation === 'watch';
  const status = opp.isToxicHalted ? 'HALTED' : watch ? 'WATCH'
    : opp.dataReadiness?.isProvisional ? 'PROV'
    : opp.score >= 80 ? 'HIGH CONVICTION'
    : 'CANDIDATE';
  card.dataset.direction = direction;

  const header = element('div', 'scanner-detail-head');
  const identity = element('div', 'scanner-detail-identity');
  identity.append(
    element('div', 'scanner-detail-eyebrow', 'POTENTIAL PLAY'),
    element('div', 'scanner-detail-title', `${opp.displayCoin || opp.coin} · ${opp.archetype === ARCHETYPES.VOL_SPIKE ? 'VOLUME ACTIVITY' : opp.archetype === ARCHETYPES.MISPRICING_ARB ? 'HL SESSION GAP' : opp.archetype}`),
    element('div', 'scanner-detail-market', [
      opp.currentPx > 0 ? `$${fmtPrice(opp.currentPx, opp.coin)}` : null,
      Number.isFinite(opp.change24h) ? `${opp.change24h >= 0 ? '+' : ''}${opp.change24h.toFixed(2)}% 24h` : null,
    ].filter(Boolean).join(' · ')),
  );
  const isContested = Boolean(opp.isToxicHalted || opp.setupEvidence?.hasConflict || opp.setupEvidence?.presentation === 'watch');
  const intensityColor = getIntensityGradientColor({
    direction,
    score: opp.score,
    isContested,
  });
  const intensity = Math.max(0, Math.min(10, Math.round((Number(opp.score) || 0) / 10)));
  const score = element('div', 'scanner-detail-score');
  const scoreValue = element('strong', 'scanner-detail-score-value', `${intensity}`);
  scoreValue.style.color = intensityColor;
  score.append(
    element('span', 'scanner-detail-score-label', 'INTENSITY'),
    scoreValue,
    element('span', 'scanner-detail-score-denom', '/10')
  );
  header.append(identity, score);

  const play = element('div', 'scanner-detail-play');
  const flags = element('div', 'scanner-detail-flags');
  let stageClass = 'scanner-detail-stage';
  if (opp.signalStage === SIGNAL_STAGES.EARLY_DCA) {
    stageClass += ' early-dca stage-early-dca';
  } else if (opp.signalStage === SIGNAL_STAGES.MID_DCA) {
    stageClass += ' early-dca stage-mid-dca';
  } else if (opp.signalStage === SIGNAL_STAGES.LATE_DCA) {
    stageClass += ' early-dca stage-late-dca';
  } else if (opp.signalStage === SIGNAL_STAGES.EARLY_CONFIRM) {
    stageClass += ' confirmed stage-early-confirm';
  } else if (opp.signalStage === SIGNAL_STAGES.MID_CONFIRM || opp.signalStage === 'CONFIRMED') {
    stageClass += ' confirmed stage-mid-confirm';
  } else if (opp.signalStage === SIGNAL_STAGES.LATE_CONFIRM) {
    stageClass += ' confirmed stage-late-confirm';
  } else if (opp.signalStage === SIGNAL_STAGES.NEUTRAL_WATCH) {
    stageClass += ' stage-watch';
  }
  const flagElements = [
    element('span', 'scanner-detail-direction', direction === 'neutral' ? 'NO BIAS' : direction.toUpperCase()),
    element('span', 'scanner-detail-status', status),
  ];
  if (opp.signalStageLabel && !['null', 'undefined', 'WATCH', status].includes(opp.signalStageLabel)) {
    flagElements.push(element('span', stageClass, opp.signalStageLabel));
  }
  flags.append(...flagElements);
  play.append(flags, element('p', 'scanner-detail-summary', playSummary(opp)));
  if (opp.signalStageReason) {
    const stageRow = element('div', 'scanner-detail-stage-reason');
    stageRow.append(element('span', 'scanner-detail-label', 'STAGE PROFILE'),
      element('span', 'scanner-detail-trigger-value', opp.signalStageReason));
    play.append(stageRow);
  }
  if (opp.triggerTag) {
    const trigger = element('div', 'scanner-detail-trigger');
    trigger.append(element('span', 'scanner-detail-label', 'SIGNAL'), element('span', 'scanner-detail-trigger-value', opp.triggerTag));
    play.append(trigger);
  }
  const refPrice = Number(opp.setupEvidence?.price) > 0 ? Number(opp.setupEvidence.price) : Number(opp.supportResistanceLevel);
  if (refPrice > 0) {
    const level = element('div', 'scanner-detail-level');
    const vwapRef = describeVwapLevel(refPrice, opp.activeIndicators || {}, opp.coin);
    const refDesc = (vwapRef && vwapRef.shortName !== 'structural VWAP') ? ` (${vwapRef.shortName})` : '';
    level.append(element('span', 'scanner-detail-label', 'REFERENCE'),
      element('span', 'scanner-detail-level-value', `$${fmtPrice(refPrice, opp.coin)}${refDesc}`));
    play.append(level);
  }
  if (Number(opp.invalidationPrice) > 0) {
    const inv = element('div', 'scanner-detail-level');
    let distText = '';
    if (opp.currentPx > 0) {
      const pctDiff = ((opp.invalidationPrice - opp.currentPx) / opp.currentPx) * 100;
      const pctFormatted = `${pctDiff >= 0 ? '+' : ''}${pctDiff.toFixed(1)}%`;
      const sigma = Number(opp.activeIndicators?.sigma30d) || null;
      let bufferNote = '';
      const refLevel = opp.supportResistanceLevel > 0
        ? opp.supportResistanceLevel
        : (Number(opp.setupEvidence?.price) > 0 ? Number(opp.setupEvidence.price) : opp.currentPx);
      if (sigma && sigma > 0 && refLevel > 0) {
        const sigmaRatio = Math.abs(opp.invalidationPrice - refLevel) / sigma;
        if (sigmaRatio >= 0.25 && sigmaRatio <= 3.5) {
          bufferNote = ` · ${sigmaRatio.toFixed(1)}σ buffer`;
        }
      }
      distText = ` (${pctFormatted}${bufferNote})`;
    }
    inv.append(element('span', 'scanner-detail-label', opp.isConfirmed ? 'INVALIDATION' : 'DCA BOUNDARY'),
      element('span', 'scanner-detail-level-value', `$${fmtPrice(opp.invalidationPrice, opp.coin)}${distText}`));
    play.append(inv);
  }

  if (Number(opp.targetPrice) > 0 && opp.currentPx > 0) {
    const tgt = element('div', 'scanner-detail-level');
    const p2R = opp.targetPrice2R || opp.targetPrice;
    const pctDiff2R = ((p2R - opp.currentPx) / opp.currentPx) * 100;
    const p3R = opp.targetPrice3R;
    const pctDiff3R = p3R ? ((p3R - opp.currentPx) / opp.currentPx) * 100 : null;
    let targetText = `$${fmtPrice(p2R, opp.coin)} (${pctDiff2R >= 0 ? '+' : ''}${pctDiff2R.toFixed(1)}%, 2R)`;
    if (p3R && Number(p3R) > 0) {
      targetText += ` · $${fmtPrice(p3R, opp.coin)} (${pctDiff3R >= 0 ? '+' : ''}${pctDiff3R.toFixed(1)}%, 3R)`;
    }
    tgt.append(element('span', 'scanner-detail-label', 'SWING TARGETS'),
      element('span', 'scanner-detail-level-value', targetText));
    play.append(tgt);
  }

  const section = element('section', 'scanner-detail-factors');
  const sectionHead = element('div', 'scanner-detail-section-head');
  sectionHead.append(element('span', '', 'SCORING FACTORS'), element('span', '', '/100'));
  section.append(sectionHead);
  const factors = FACTORS.map(([label, key]) => ({ label, key, value: Number(opp[key]) }))
    .filter(({ key, value }) => Number.isFinite(value) && value > 0
      && (key !== 'fundScore' || value >= FUNDING_STRESS_DISPLAY_MIN_SCORE))
    .sort((a, b) => b.value - a.value);
  if (!factors.length) section.append(element('div', 'scanner-detail-no-factors', 'No elevated factor readings available.'));
  for (const { label, key, value } of factors) {
    const group = element('div', 'scanner-detail-factor-group');
    group.dataset.factor = key;
    const row = element('div', 'scanner-detail-factor-row');
    const meter = element('span', 'scanner-detail-factor-track');
    const fill = element('span', 'scanner-detail-factor-fill');
    fill.style.width = `${Math.max(0, Math.min(100, value))}%`;
    meter.append(fill);
    row.append(element('span', 'scanner-detail-factor-name', label), meter,
      element('span', 'scanner-detail-factor-value', `${Math.round(value)}`));
    group.append(row);
    const subgroups = factorSubgroups(opp, key);
    if (subgroups.length) {
      const list = element('div', 'scanner-detail-subgroups');
      for (const { label: subgroupLabel, value: subgroupValue } of subgroups) {
        const subgroup = element('div', 'scanner-detail-subgroup');
        subgroup.append(element('span', 'scanner-detail-subgroup-label', subgroupLabel),
          element('span', 'scanner-detail-subgroup-value', subgroupValue));
        list.append(subgroup);
      }
      group.append(list);
    }
    section.append(group);
  }

  const notes = element('div', 'scanner-detail-notes');
  if (opp.dataReadiness?.isProvisional) {
    notes.append(element('div', 'scanner-detail-note',
      `PROVISIONAL · ${opp.dataReadiness.availableInputs}/${opp.dataReadiness.requiredInputs} core inputs`));
  }
  if (opp.setupEvidence?.hasConflict) {
    notes.append(element('div', 'scanner-detail-note',
      `MIXED · ${(opp.setupEvidence.conflicts || []).join('; ') || 'opposing evidence'}`));
  }
  if (opp.setupEvidence?.kind === 'cvd-oscillator-candidate') {
    notes.append(element('div', 'scanner-detail-note', 'CVD oscillator is OHLCV-derived; its sign is price/CVD distance, not volume-delta direction. The closed reading uses the preceding bar; it does not measure signed taker flow.'));
  }
  if (opp.isToxicHalted) notes.append(element('div', 'scanner-detail-note', 'Toxic flow halt is active.'));
  detailBody.replaceChildren(header, play);
  if (notes.hasChildNodes()) detailBody.append(notes);
  const signals = liveSignals(opp);
  if (signals) detailBody.append(signals);
  const sample = createWhaleWalletSample(opp.whaleData?.positionGrowth?.sample, opp.displayCoin || opp.coin);
  if (sample) {
    detailBody.append(sample);
    sample.querySelector('details').open = Boolean(walletsOpen);
    if (summaryFocused) sample.querySelector('summary').focus({ preventScroll: true });
    if (focusedWallet) {
      const input = [...sample.querySelectorAll('input')].find(node => node.dataset.walletAddress === focusedWallet);
      input?.focus({ preventScroll: true });
      if (input && selection) input.setSelectionRange(...selection);
    }
  }
  detailBody.append(section);
  card.scrollTop = preserveScroll ? previousScroll : 0;
}

export function showScannerDetail(root) {
  const opp = root?._scannerOpp;
  if (!opp) return;
  if (activeRoot === root && detailCard?.isConnected && !detailCard.hidden) return;
  if (activeRoot && activeRoot !== root) hideScannerDetail();
  activeRoot = root;
  renderCard(opp);
  root.removeAttribute('title');
  root.setAttribute('aria-describedby', detailCard.id);
  root.setAttribute('aria-expanded', 'true');
  root.setAttribute('aria-controls', detailCard.id);
  detailCard.hidden = false;
  positionCard(root);
}

export function toggleScannerDetail(root) {
  if (activeRoot === root) hideScannerDetail(root);
  else showScannerDetail(root);
}

export function refreshScannerDetail(root) {
  if (activeRoot !== root || !root?._scannerOpp) return;
  renderCard(root._scannerOpp, { preserveScroll: true });
  root.removeAttribute('title');
}

export function hideScannerDetail(root) {
  if (!activeRoot || (root && root !== activeRoot)) return;
  activeRoot.removeAttribute('aria-describedby');
  activeRoot.setAttribute('aria-expanded', 'false');
  activeRoot = null;
  if (detailCard) {
    detailCard.hidden = true;
    if (detailCard.contains(document.activeElement)) document.activeElement.blur();
  }
}

if (typeof window !== 'undefined') {
  document.addEventListener('click', event => {
    if (activeRoot && !detailCard?.contains(event.target) && !activeRoot.contains(event.target)) hideScannerDetail();
  });
}
