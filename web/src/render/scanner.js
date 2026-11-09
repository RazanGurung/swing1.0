/**
 * Scanner rendering - High-performance DOM-pooled renderer for the
 * real-time market opportunity scanner.
 */

import { AppState } from '../state/store.js';
import { isFlowSnapshotEligible, getEligibleWhalePosition } from '../state/market-trades.js';
import { renderWhaleWalletFeed } from './whale-wallets.js';
import { fmtPrice, fmtVol } from '../utils/format.js';
import { getPaletteColor } from '../services/color-palette.js';
import { isHideListed, subscribeHideList } from '../services/hide-list-store.js';
import {
  evaluateMarketUniverse,
  DEFAULT_MIN_SCANNER_OI,
  DEFAULT_MIN_SCANNER_VOL,
  meetsScannerLiquidityFloor,
  isScannerSnapshotFresh,
  computeScannerRankingQuality,
  ARCHETYPES,
  SIGNAL_STAGES,
  FUNDING_STRESS_DISPLAY_MIN_SCORE,
} from '../services/scanner-service.js';
import { getScannerHydrationStatus, syncScannerHydration } from '../services/rvwap-source-service.js';
import { toggleScannerDetail, hideScannerDetail, refreshScannerDetail } from './scanner-detail.js';
import { renderSignalRadar } from '../ui/signal-radar.js';

let lastScannerDiagnostics = [];
export function getScannerDebugState() {
  return { renderedAt: lastScannerRenderAt, hydration: getScannerHydrationStatus(),
    evaluations: lastScannerDiagnostics.map(row => ({ ...row })) };
}

import { getIntensityGradientColor, blendHexColors } from './scanner-colors.js';

export { getIntensityGradientColor, blendHexColors };

let scannerRenderPending = false;
let lastScannerRenderAt = -Infinity;
const SCANNER_RENDER_INTERVAL_MS = 1000;

/**
 * Returns uniform intensity gradient color for a scanner setup.
 * Deprecated wrapper preserved for backward compatibility.
 */
export function getArchetypeColor(archetype, score, direction = 'neutral') {
  return getIntensityGradientColor({ direction, score });
}

export const ARCHETYPE_SHORT_NAMES = Object.freeze({
  [ARCHETYPES.WHALE_DISTRIBUTION]: 'WHALE SELL',
  [ARCHETYPES.WHALE_ACCUMULATION]: 'WHALE BUY',
  [ARCHETYPES.ABSORPTION_LONG]: 'ABSORB LONG',
  [ARCHETYPES.ABSORPTION_SHORT]: 'ABSORB SHORT',
  [ARCHETYPES.CVD_LONG]: 'CVD LONG',
  [ARCHETYPES.CVD_SHORT]: 'CVD SHORT',
  [ARCHETYPES.MISPRICING_ARB]: 'SESSION GAP',
  [ARCHETYPES.TOP_BREAKDOWN]: 'TOP BREAK',
  [ARCHETYPES.BREAKDOWN_SHORT]: 'BREAKDOWN',
  [ARCHETYPES.TOP_PULLBACK]: 'TOP PULLBACK',
  [ARCHETYPES.RECOVERY_RALLY]: 'RECOVERY',
  [ARCHETYPES.SHORT_SQUEEZE]: 'SHORT SQZ',
  [ARCHETYPES.LONG_SQUEEZE]: 'LONG SQZ',
  [ARCHETYPES.MOMENTUM_LONG]: 'MOMENTUM',
  [ARCHETYPES.MOMENTUM_SHORT]: 'MOMENTUM',
  [ARCHETYPES.BREAKOUT_LONG]: 'BREAKOUT',
  [ARCHETYPES.CLIMAX_BOTTOM]: 'CLIMAX BOT',
  [ARCHETYPES.CLIMAX_TOP]: 'CLIMAX TOP',
  [ARCHETYPES.BOTTOM_REV]: 'BOTTOM REV',
  [ARCHETYPES.VWAP_RESIST]: 'VWAP RESIST',
  [ARCHETYPES.VWAP_SUPPORT]: 'VWAP SUPPORT',
  [ARCHETYPES.VOL_SQUEEZE]: 'VOL SQZ',
  [ARCHETYPES.HIGH_TURNOVER]: 'TURNOVER',
  [ARCHETYPES.VOL_SPIKE]: 'VOL ACTIVITY',
  [ARCHETYPES.LIQ_FLUSH]: 'LIQ FLUSH',
  [ARCHETYPES.LIQ_MAGNET]: 'LIQ MAGNET',
  [ARCHETYPES.LIQ_SWEEP_REV]: 'LIQ SWEEP',
  [ARCHETYPES.VP_VAH_BREAK]: 'ABOVE VAH',
  [ARCHETYPES.VP_VAL_BREAK]: 'BELOW VAL',
  [ARCHETYPES.VP_RANGE_FADE]: 'VP FADE',
  [ARCHETYPES.EXTENDED]: 'EXTENDED',
  [ARCHETYPES.WATCH]: 'WATCH',
});

const ARCHETYPE_DISPLAY_NAMES = Object.freeze({
  [ARCHETYPES.VOL_SPIKE]: 'VOLUME ACTIVITY',
  [ARCHETYPES.MISPRICING_ARB]: 'HL SESSION GAP',
  [ARCHETYPES.WHALE_DISTRIBUTION]: 'LARGE-TRADE SELL PRESSURE',
  [ARCHETYPES.WHALE_ACCUMULATION]: 'LARGE-TRADE BUY PRESSURE',
  [ARCHETYPES.VP_VAH_BREAK]: 'ABOVE VAH',
  [ARCHETYPES.VP_VAL_BREAK]: 'BELOW VAL',
});

/**
 * Creates a recycled row element in the scanner list.
 * Follows the node-pooling pattern from mispricing.js.
 */
function createScannerRow() {
  const root = document.createElement('div');
  root.className = 'scanner-card';
  root.setAttribute('data-action', 'switchCoin');
  root.setAttribute('role', 'button');
  root.setAttribute('aria-haspopup', 'dialog');
  root.setAttribute('aria-expanded', 'false');
  root.tabIndex = 0;
  root.addEventListener('click', () => toggleScannerDetail(root));
  root.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') hideScannerDetail(root);
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      root.click();
    }
  });

  const left = document.createElement('div');
  left.className = 'scanner-card-left';

  const coin = document.createElement('span');
  coin.className = 'scanner-card-coin';

  const price = document.createElement('span');
  price.className = 'scanner-card-price';

  const change = document.createElement('span');
  change.className = 'scanner-card-change';

  left.append(coin, price, change);

  const play = document.createElement('div');
  play.className = 'scanner-card-play';
  const playTop = document.createElement('div');
  playTop.className = 'scanner-card-play-top';
  const direction = document.createElement('span');
  direction.className = 'scanner-card-direction';
  const status = document.createElement('span');
  status.className = 'scanner-card-status';
  playTop.append(direction, status);
  const archetype = document.createElement('span');
  archetype.className = 'scanner-card-archetype';
  const trigger = document.createElement('span');
  trigger.className = 'scanner-card-trigger';
  play.append(playTop, archetype, trigger);

  const score = document.createElement('div');
  score.className = 'scanner-card-score';
  const badge = document.createElement('span');
  badge.className = 'scanner-card-badge';
  const meter = document.createElement('span');
  meter.className = 'scanner-card-meter';
  const meterFill = document.createElement('span');
  meterFill.className = 'scanner-card-meter-fill';
  meter.append(meterFill);
  score.append(badge, meter);
  const evidence = document.createElement('div');
  evidence.className = 'scanner-card-evidence';

  root.append(left, play, score, evidence);
  return { root, coin, price, change, direction, archetype, status, badge, meterFill, trigger, evidence };
}

function ensureScannerRows(container, opportunities) {
  let rows = container._scannerRows;
  const poolOk = Array.isArray(rows)
    && rows[0]?.root?.isConnected
    && rows[0].root.parentElement === container;

  if (!poolOk) {
    while (container.firstChild) container.removeChild(container.firstChild);
    rows = [];
  }
  // Keep each ticker's anchor stable as live scores change the ranking.
  const byCoin = new Map(rows.map(row => [row.root.dataset.arg, row]));
  const coins = new Set(opportunities.map(opp => opp.coin));
  const spareRows = rows.filter(row => !coins.has(row.root.dataset.arg));
  rows = opportunities.map(opp => byCoin.get(opp.coin) || spareRows.pop() || createScannerRow());
  for (const row of spareRows) {
    hideScannerDetail(row.root);
    row.root.remove();
  }
  for (const [index, row] of rows.entries()) {
    // A recycled anchor must not carry the previous ticker's open detail.
    if (row.root.dataset.arg && row.root.dataset.arg !== opportunities[index].coin) hideScannerDetail(row.root);
    if (container.children[index] !== row.root) container.insertBefore(row.root, container.children[index] || null);
  }
  container._scannerRows = rows;
  return rows;
}

export function renderScanner({ paint = true } = {}) {
  if (paint) renderWhaleWalletFeed();
  bindScannerTabKeys();
  const container = document.getElementById('scannerList');
  if (paint && !container) return;
  lastScannerRenderAt = Date.now();

  // Pre-filter universe entries that meet minimum institutional liquidity floor
  // and trigger background 4h candle hydration so unselected tickers have authoritative RVWAP & Volume Profile data
  const qualifiedEntries = [];
  const entries = Object.entries(AppState.market?.assetSnapshots || {});
  for (const [coin, snap] of entries) {
    if (!coin || !snap) continue;
    if (!isScannerSnapshotFresh(snap)) continue;
    if (typeof isHideListed === 'function' && isHideListed(coin)) continue;
    if (!meetsScannerLiquidityFloor(snap)) continue;
    const oi = Number(snap.oi) || 0;
    const dayNtlVlm = Number(snap.dayNtlVlm) || 0;
    const isCurrent = Boolean(AppState.trading?.currentCoin
      && String(coin).toUpperCase() === String(AppState.trading.currentCoin).toUpperCase());
    qualifiedEntries.push({
      coin,
      maxLiq: Math.max(oi, dayNtlVlm),
      isCurrent,
    });
  }

  // Sort: active chart coin first, then highest liquidity descending
  qualifiedEntries.sort((a, b) => {
    if (a.isCurrent) return -1;
    if (b.isCurrent) return 1;
    return b.maxLiq - a.maxLiq;
  });
  const qualifiedCoins = qualifiedEntries.map((e) => e.coin);

  if (typeof syncScannerHydration === 'function') {
    syncScannerHydration(qualifiedCoins);
  }

  // Evaluate full market universe
  const scannerEvaluations = [];
  const now = Date.now();
  const opportunities = evaluateMarketUniverse({
    now,
    assetSnapshots: AppState.market.assetSnapshots,
    allMids: AppState.market.allMids,
    lastPriceUpdateAt: AppState.market.lastPriceUpdateAt,
    liquidationCache: AppState.market.liquidationCache,
    stockMispricing: AppState.market.stockMispricing,
    currentCoin: AppState.trading.currentCoin,
    coinIndicatorCache: AppState.market.coinIndicatorCache,
    cvdReadings: AppState.market.cvdReadings,
    flowCache: AppState.market.flowCache,
    whaleFlowCache: AppState.market.whaleFlowCache,
    getPositionGrowth: coin => getEligibleWhalePosition(AppState.market, coin, AppState.connection),
    isFlowEligible: (coin) => isFlowSnapshotEligible(AppState.market, coin, {
      acceptedTradeCoins: AppState.connection.acceptedTradeCoins,
      marketEpoch: AppState.connection.marketEpoch,
      marketState: AppState.connection.marketState,
    }),
    largeTradeCache: AppState.market.largeTradeCache,
    newsByCoin: AppState.market.newsByCoin,
    activeCopilotSignal: AppState.market.activeCopilotSignal || AppState.market.activeJevSignal,
    copilotSignalsByCoin: AppState.market.copilotSignalsByCoin || AppState.market.jevSignalsByCoin,
    activeJevSignal: AppState.market.activeCopilotSignal || AppState.market.activeJevSignal,
    jevSignalsByCoin: AppState.market.copilotSignalsByCoin || AppState.market.jevSignalsByCoin,
    minScore: 15,
    minOi: DEFAULT_MIN_SCANNER_OI,
    minDayVol: DEFAULT_MIN_SCANNER_VOL,
    isHideListed,
    onEvaluation: (evaluation) => scannerEvaluations.push(evaluation),
  });

  lastScannerDiagnostics = scannerEvaluations.slice(0, 200).map(({ coin, output, sourceContext }) => ({
    coin, score: output.score, archetype: output.archetype, direction: output.setupDirection,
    revision: sourceContext.scannerRevision, candleEligibility: { ...sourceContext.candleEligibility },
    verifiedAt: sourceContext.candleSourceMeta?.verifiedAt || 0,
    rankingQuality: output.rankingQuality ? { ...output.rankingQuality } : null,
    readiness: output.dataReadiness?.status, liveEstimate: sourceContext.indicatorQuality?.liveEstimate === true,
  }));

  AppState.market.scannerOpportunities = opportunities;

  // Source maintenance continues without card paints.
  if (!paint || !container) {
    if (!AppState.ui.scannerPanelVisible) hideScannerDetail();
    return;
  }

  if (!opportunities.length) {
    hideScannerDetail();
    container._scannerRows = null;
    container.innerHTML = '<div class="empty-state" style="padding:16px 8px;font-size:9px;text-align:center;color:var(--text2);">No tickers meet opportunity threshold</div>';
    return;
  }

  const bullishColor = getPaletteColor('bullish') || '#22cce6';
  const bearishColor = getPaletteColor('bearish') || '#ff5050';
  const nodes = ensureScannerRows(container, opportunities);

  opportunities.forEach((opp, i) => {
    const node = nodes[i];
    const isUp = opp.change24h >= 0;
    const changeCol = isUp ? bullishColor : bearishColor;
    const contested = opp.setupEvidence?.presentation === 'watch';
    const mixed = opp.setupEvidence?.hasConflict === true;
    const direction = ['long', 'short'].includes(opp.setupDirection)
      ? opp.setupDirection : 'neutral';
    const isContested = contested || mixed || Boolean(opp.isToxicHalted);
    const badgeCol = getIntensityGradientColor({
      direction,
      score: opp.score,
      isContested,
      bullishColor,
      bearishColor,
    });

    // Attributes for instant switch & pre-warm hover
    node.root.setAttribute('data-arg', opp.coin);
    node.root._scannerOpp = opp;
    node.root.classList.toggle('active-coin', Boolean(AppState.trading?.currentCoin
      && String(opp.coin).toUpperCase() === String(AppState.trading.currentCoin).toUpperCase()));

    node.coin.textContent = opp.displayCoin;
    node.price.textContent = opp.currentPx > 0 ? fmtPrice(opp.currentPx, opp.coin) : '—';
    node.change.textContent = `${isUp ? '+' : ''}${opp.change24h.toFixed(2)}%`;
    node.change.style.color = changeCol;

    const shortArchetype = (contested && opp.archetype === ARCHETYPES.VP_RANGE_FADE) ? 'VP WATCH'
      : opp.archetype === ARCHETYPES.LIQ_SWEEP_REV && ['long', 'short'].includes(opp.setupDirection)
      ? `SWEEP ${opp.setupDirection.toUpperCase()}`
      : [ARCHETYPES.SHORT_SQUEEZE, ARCHETYPES.LONG_SQUEEZE].includes(opp.archetype) && opp.setupEvidence?.kind === 'funding-pressure'
        ? `SQZ RISK ${opp.setupDirection === 'long' ? 'L' : 'S'}`
      : ARCHETYPE_SHORT_NAMES[opp.archetype] || opp.archetype;
    const provisional = opp.dataReadiness?.isProvisional === true;
    node.root.dataset.direction = direction;
    node.direction.textContent = direction === 'neutral' ? 'NO BIAS' : direction.toUpperCase();
    node.direction.style.color = direction === 'long' ? bullishColor : direction === 'short' ? bearishColor : '#e5a50a';
    node.archetype.textContent = shortArchetype;
    const rankingQuality = opp.rankingQuality || computeScannerRankingQuality(opp);
    const isWatch = opp.isToxicHalted ? false : (rankingQuality.status === 'watch' || mixed || contested || direction === 'neutral');
    const isProv = !isWatch && !opp.isToxicHalted && provisional;
    let statusText = 'CANDIDATE';
    if (opp.isToxicHalted) {
      statusText = 'HALTED';
    } else if (isWatch) {
      statusText = 'WATCH';
    } else if (isProv) {
      statusText = 'PROV';
    } else if (opp.signalStageLabel) {
      statusText = opp.signalStageLabel;
    }
    node.status.textContent = statusText;
    node.status.classList.toggle('warning', mixed || contested || opp.isToxicHalted);
    const isStageActive = !isWatch && !isProv && !opp.isToxicHalted;
    node.status.classList.toggle('stage-early-dca', isStageActive && opp.signalStage === SIGNAL_STAGES.EARLY_DCA);
    node.status.classList.toggle('stage-mid-dca', isStageActive && opp.signalStage === SIGNAL_STAGES.MID_DCA);
    node.status.classList.toggle('stage-late-dca', isStageActive && opp.signalStage === SIGNAL_STAGES.LATE_DCA);
    node.status.classList.toggle('stage-early-confirm', isStageActive && opp.signalStage === SIGNAL_STAGES.EARLY_CONFIRM);
    node.status.classList.toggle('stage-mid-confirm', isStageActive && (opp.signalStage === SIGNAL_STAGES.MID_CONFIRM || opp.signalStage === 'CONFIRMED'));
    node.status.classList.toggle('stage-late-confirm', isStageActive && opp.signalStage === SIGNAL_STAGES.LATE_CONFIRM);
    node.status.classList.toggle('stage-watch', isWatch || opp.signalStage === SIGNAL_STAGES.NEUTRAL_WATCH);
    node.status.classList.toggle('confirmed', isStageActive && (opp.isConfirmed || opp.signalStage === SIGNAL_STAGES.CONFIRMED));
    node.status.classList.toggle('early-dca', isStageActive && (opp.isEarlyDca || opp.signalStage === SIGNAL_STAGES.EARLY_DCA));
    const intensity = Math.max(0, Math.min(10, Math.round((Number(opp.score) || 0) / 10)));
    node.badge.textContent = String(intensity);
    node.badge.classList.toggle('provisional', provisional);
    node.evidence.textContent = [
      provisional ? `PROV · ${opp.dataReadiness.availableInputs}/${opp.dataReadiness.requiredInputs} core inputs` : '',
      mixed ? `MIXED · ${(opp.setupEvidence.conflicts || []).join('; ') || 'opposing evidence'}` : '',
      opp.isToxicHalted ? 'HALTED · toxic flow' : '',
      opp.whaleData?.positionGrowth?.isEligible && ['long', 'short'].includes(opp.whaleData.positionGrowth.direction)
        ? `Sampled wallets net ${opp.whaleData.positionGrowth.direction.toUpperCase()} growth` : '',
      rankingQuality.status === 'watch' && !mixed && direction !== 'neutral'
        ? `WATCH · ${rankingQuality.reason}` : '',
    ].filter(Boolean).join(' · ');
    node.evidence.hidden = !node.evidence.textContent;
    node.badge.style.color = badgeCol;
    node.meterFill.style.width = `${Math.max(0, Math.min(100, intensity * 10))}%`;
    node.meterFill.style.backgroundColor = badgeCol;

    const rawTrigger = (opp.triggerTag || '').replace(/\s*·\s*watch$/i, '');
    node.trigger.textContent = rawTrigger;
    node.trigger.hidden = !rawTrigger;
    // The button derives its accessible name from the rendered contents.
    // A separately assembled label can disagree with the browser's text order.
    node.trigger.style.color = opp.isToxicHalted
      ? bearishColor
      : ((opp.hasCopilotFriction || opp.hasJevFriction) ? '#e5a50a' : (rawTrigger.includes('Copilot') || rawTrigger.includes('Jev') ? 'var(--accent, #22cce6)' : ''));

    // Detailed diagnostic text with multi-horizon indicators and macro context
    const ind = opp.activeIndicators;
    const macroExtremes = (opp.ath > 0 && opp.atl > 0 && opp.distFromAthPct !== null && opp.rangePercentile !== null)
      ? `Available-history Range: High: $${fmtPrice(opp.ath, opp.coin)} (${opp.distFromAthPct >= 0 ? '+' : ''}${opp.distFromAthPct.toFixed(1)}%) | Low: $${fmtPrice(opp.atl, opp.coin)} (${opp.distFromAtlPct >= 0 ? '+' : ''}${opp.distFromAtlPct.toFixed(1)}%) | Range: ${opp.rangePercentile.toFixed(1)}%`
      : null;

    const activeSig = opp.copilotSignal || opp.jevSignal;
    const hasFriction = opp.hasCopilotFriction || opp.hasJevFriction;
    const copilotInfo = activeSig
      ? `Copilot: ${activeSig.action} (${Math.round((activeSig.conviction || 0) * 100)}% conviction${opp.isToxicHalted ? ' · TOXIC HALT' : (hasFriction ? ' · OPPOSING FRICTION' : '')})`
      : null;

    node.root._scannerDetailText = [
      `${opp.displayCoin} (${opp.coin}) · Intensity: ${intensity}/10 [Intensity grade: ${opp.letterGrade || 'C'}]`,
      opp.signalStageLabel
        ? `Signal Stage: ${opp.signalStageLabel} (${opp.signalStageReason || 'Signal assessment'})` : null,
      opp.invalidationPrice
        ? `${opp.isConfirmed ? 'Technical Invalidation' : 'DCA Boundary'}: $${fmtPrice(opp.invalidationPrice, opp.coin)}` : null,
      opp.executionProfile?.guidance
        ? `Execution: ${opp.executionProfile.guidance}` : null,
      opp.dataReadiness?.isProvisional
        ? `Input coverage: ${opp.dataReadiness.availableInputs}/${opp.dataReadiness.requiredInputs} core sources currently available; awaiting ${opp.dataReadiness.missingInputs.join(', ')}`
        : 'Input coverage: all core sources available',
      `Archetype: ${ARCHETYPE_DISPLAY_NAMES[opp.archetype] || opp.archetype}${opp.setupEvidence?.kind === 'funding-pressure' ? ' RISK (funding)' : ''}`,
      `Bias: ${opp.setupDirection === 'long' ? 'LONG' : opp.setupDirection === 'short' ? 'SHORT' : 'NEUTRAL'} · ${opp.setupEvidence?.confirmation || 'candidate'}${contested ? ' (watch)' : ''}`,
      mixed ? `Evidence conflicts: ${(opp.setupEvidence.conflicts || []).join('; ') || 'mixed evidence'}. Directional confirmation is pending.` : null,
      'Score measures opportunity intensity out of 10; confirmation is assessed separately.',
      opp.cvdData?.cvdValue !== null && opp.cvdData?.cvdValue !== undefined
        ? 'CVD oscillator sign is price/CVD distance, not signed-volume direction; the closed reading uses the preceding bar.' : null,
      `Ranking: ${rankingQuality.reason}`,
      opp.tacticalGuidance ? opp.tacticalGuidance : null,
      copilotInfo,
      macroExtremes,
      macroExtremes ? 'Range extremes reflect available stored history; complete lifetime coverage is not guaranteed.' : null,
      `Factors: Ext: ${opp.extScore} | Liqs: ${opp.liqScore} | Vol: ${opp.volScore}${opp.fundScore >= FUNDING_STRESS_DISPLAY_MIN_SCORE ? ` | Funding stress: ${opp.fundScore}` : ''} | VWAP: ${opp.vwapScore} | VP: ${opp.vpScore || 0} | Pool: ${opp.poolScore || 0} | CVD: ${opp.cvdScore || 0} | Whale: ${opp.whaleScore || 0}${opp.newsScore > 0 ? ' | News: ' + opp.newsScore : ''}`,
      opp.fundScore >= FUNDING_STRESS_DISPLAY_MIN_SCORE
        ? `Current Predicted Funding: ${opp.funding >= 0 ? '+' : ''}${opp.funding.toFixed(4)}% / hour` : null,
      opp.vpData?.poc > 0 ? `Monthly VP: POC: $${fmtPrice(opp.vpData.poc, opp.coin)} | VAH: $${fmtPrice(opp.vpData.vah, opp.coin)} | VAL: $${fmtPrice(opp.vpData.val, opp.coin)} (${opp.vpData.distToPocPct >= 0 ? '+' : ''}${opp.vpData.distToPocPct.toFixed(1)}% vs POC)` : null,
      opp.poolData?.poolNotional > 0 ? `Liquidity Pool: $${fmtVol(opp.poolData.poolNotional)} (${opp.poolData.magnetSide}, ${opp.poolData.nearestDistPct >= 0 ? '+' : ''}${opp.poolData.nearestDistPct.toFixed(1)}% away)` : null,
      (ind?.isAvwapBullStack || ind?.isAvwapBearStack) ? `AVWAP Confluence: ${ind.isAvwapBullStack ? 'Bullish Multi-Horizon Stack (Price > WTD > MTD > QTD > YTD)' : 'Bearish Multi-Horizon Stack (Price < WTD < MTD < QTD < YTD)'}` : null,
      (ind?.isMacroBullStack || ind?.isMacroBearStack) ? `Rolling VWAP: ${ind.isMacroBullStack ? 'Bullish Stack (Price > 7D > 30D > 90D)' : 'Bearish Stack (Price < 7D < 30D < 90D)'}` : null,
      opp.cvdData?.cvdValue !== null && opp.cvdData?.cvdValue !== undefined ? `90D CVD Oscillator: ${opp.cvdData.cvdValue >= 0 ? '+' : ''}${opp.cvdData.cvdValue.toFixed(3)}${opp.cvdData.isConfluenceCounterLong ? ' (Late-week bull counter confluence · extreme discount floor)' : opp.cvdData.isConfluenceCounterShort ? ' (Late-week bear counter confluence · extreme premium ceiling)' : opp.cvdData.isExtremeFloor ? ' (Extreme lower price floor · oversold discount)' : opp.cvdData.isExtremeCeiling ? ' (Extreme upper price ceiling · overbought premium)' : opp.cvdData.isBullishDiv ? (opp.change24h <= -0.2 ? ' (Bullish reversal candidate versus 24h price)' : ' (Bullish follow-through candidate versus 24h price)') : opp.cvdData.isBearishDiv ? ' (Bearish reversal candidate versus 24h price)' : ''}` : null,
      opp.whaleData?.totalWhale > 0 ? `Whale Flow: $${fmtVol(opp.whaleData.totalWhale)} (${opp.whaleData.flowSide}, ${opp.whaleData.whaleImbalance >= 0 ? '+' : ''}${Math.round(opp.whaleData.whaleImbalance * 100)}% flow delta)` : null,
      opp.newsData?.count > 0 ? `Breaking Catalysts: ${opp.newsData.count} stories (${opp.newsData.dominantSentiment})` : null,
      opp.newsData?.excludedCount > 0 || opp.newsData?.duplicateCount > 0 ? `News scoring: ${opp.newsData.excludedCount || 0} unrelated stories and ${opp.newsData.duplicateCount || 0} duplicate headlines excluded.` : null,
      ind?.avwapHigh > 0 ? `Anchor High VWAP: $${fmtPrice(ind.avwapHigh, opp.coin)} (Anchored to cycle peak $${fmtPrice(ind.avwaps?.highPrice || opp.ath, opp.coin)}${ind.avwaps?.highBars ? ', ' + ind.avwaps.highBars + ' bars ago' : ''} | Price ${ind.distToAvwapHighPct >= 0 ? '+' : ''}${ind.distToAvwapHighPct.toFixed(2)}% ${ind.distToAvwapHighPct >= 0 ? 'above' : 'below'} Anchor High AVWAP)` : null,
      ind?.avwapLow > 0 ? `Anchor Low VWAP: $${fmtPrice(ind.avwapLow, opp.coin)} (Anchored to cycle trough $${fmtPrice(ind.avwaps?.lowPrice || opp.atl, opp.coin)}${ind.avwaps?.lowBars ? ', ' + ind.avwaps.lowBars + ' bars ago' : ''} | Price ${ind.distToAvwapLowPct >= 0 ? '+' : ''}${ind.distToAvwapLowPct.toFixed(2)}% ${ind.distToAvwapLowPct >= 0 ? 'above' : 'below'} Anchor Low AVWAP)` : null,
      ind?.avwapYear > 0 ? `Yearly Open AVWAP (YTD): $${fmtPrice(ind.avwapYear, opp.coin)} (Anchored Jan 1 00:00 UTC open | Price ${ind.distToAvwapYearPct >= 0 ? '+' : ''}${ind.distToAvwapYearPct.toFixed(2)}% ${ind.distToAvwapYearPct >= 0 ? 'above' : 'below'} YTD AVWAP)` : null,
      ind?.avwapQuarter > 0 ? `Quarterly Open AVWAP (QTD): $${fmtPrice(ind.avwapQuarter, opp.coin)} (Anchored quarter open 00:00 UTC | Price ${ind.distToAvwapQuarterPct >= 0 ? '+' : ''}${ind.distToAvwapQuarterPct.toFixed(2)}% ${ind.distToAvwapQuarterPct >= 0 ? 'above' : 'below'} QTD AVWAP)` : null,
      ind?.avwapMonth > 0 ? `Monthly Open AVWAP (MTD): $${fmtPrice(ind.avwapMonth, opp.coin)} (Anchored 1st of month 00:00 UTC open | Price ${ind.distToAvwapMonthPct >= 0 ? '+' : ''}${ind.distToAvwapMonthPct.toFixed(2)}% ${ind.distToAvwapMonthPct >= 0 ? 'above' : 'below'} MTD AVWAP)` : null,
      ind?.avwapWeek > 0 ? `Weekly Open AVWAP (WTD): $${fmtPrice(ind.avwapWeek, opp.coin)} (Anchored Monday 00:00 UTC open | Price ${ind.distToAvwapWeekPct >= 0 ? '+' : ''}${ind.distToAvwapWeekPct.toFixed(2)}% ${ind.distToAvwapWeekPct >= 0 ? 'above' : 'below'} WTD AVWAP)` : null,
      ind?.vwap30d > 0 ? `30D Raw Rolling VWAP: $${fmtPrice(ind.vwap30d, opp.coin)} (30-day rolling window | Price ${ind.distTo30dPct >= 0 ? '+' : ''}${ind.distTo30dPct.toFixed(2)}% ${ind.distTo30dPct >= 0 ? 'above' : 'below'} 30D VWAP)` : null,
      ind?.vwap90d > 0 ? `90D Raw Rolling VWAP: $${fmtPrice(ind.vwap90d, opp.coin)}${Number.isFinite(ind.distTo90dPct) ? ` (90-day rolling window | Price ${ind.distTo90dPct >= 0 ? '+' : ''}${ind.distTo90dPct.toFixed(2)}% ${ind.distTo90dPct >= 0 ? 'above' : 'below'} 90D VWAP)` : ' (90-day rolling window)'}` : null,
      ind?.vwap7d > 0 ? `7D Raw Rolling VWAP: $${fmtPrice(ind.vwap7d, opp.coin)} (7-day rolling window | Price ${ind.distTo7dPct >= 0 ? '+' : ''}${ind.distTo7dPct.toFixed(2)}% ${ind.distTo7dPct >= 0 ? 'above' : 'below'} 7D VWAP)` : null,
      (ind?.vwap7d > 0 || ind?.vwap30d > 0 || ind?.vwap90d > 0 || ind?.avwapWeek > 0 || ind?.avwapMonth > 0 || ind?.avwapYear > 0) ? 'Scanner levels use raw VWAP benchmarks; chart VWAP lines are smoothed.' : null,
      opp.whaleData?.hasConflict ? 'Whale evidence: latest print opposes aggregate flow; aggregate direction takes precedence.' : null,
      ind?.lastWhaleMarker ? `Large Print: ${ind.lastWhaleMarker.isBuy ? 'Buy' : (opp.activeIndicators?.isWhaleAbsorption ? 'Sell (absorption hypothesis)' : 'Sell')} @ $${fmtPrice(ind.lastWhaleMarker.price, opp.coin)}` : null,
      ind?.cvdDelta !== null && ind?.cvdDelta !== undefined ? `Active Chart CVD: $${fmtVol(ind.cvdDelta)}` : null,
      opp.vwapMetrics?.vwap > 0 && !ind?.vwap30d ? `Estimated 24h Price Baseline: $${fmtPrice(opp.vwapMetrics.vwap, opp.coin)} (Heuristic 24h volume-weighted price baseline | Price ${opp.vwapMetrics.distPct >= 0 ? '+' : ''}${opp.vwapMetrics.distPct.toFixed(2)}% ${opp.vwapMetrics.distPct >= 0 ? 'above' : 'below'} 24h baseline | Band: ${opp.vwapMetrics.bandRatio.toFixed(2)}x)` : null,
      `24h Vol: $${fmtVol(opp.dayNtlVlm)} · OI: $${fmtVol(opp.oi)}`,
      opp.liqData?.totalVal > 0 ? `Recent Liqs: $${fmtVol(opp.liqData.totalVal)} (${opp.liqData.dominantSide}${opp.liqData.val3m > 0 ? ', $' + fmtVol(opp.liqData.val3m) + ' in <3m' : ''})` : null,
      opp.mispricingDeviation ? `Stock Mispricing: ${opp.mispricingDeviation.toFixed(2)}%` : null,
      'Click to load chart and ticket',
    ].filter(Boolean).join('\n');
    if (node.root.hasAttribute('aria-describedby')) refreshScannerDetail(node.root);
  });
}

/**
 * Switches the left rail between opportunities, live feeds and market news.
 */
const boundScannerTabs = new WeakSet();
function bindScannerTabKeys() {
  const views = ['opps', 'feeds', 'news'];
  const tabs = ['scannerTabOpps', 'scannerTabFeeds', 'scannerTabNews'].map((id) => document.getElementById(id));
  for (const [index, tab] of tabs.entries()) {
    if (!tab || boundScannerTabs.has(tab)) continue;
    boundScannerTabs.add(tab);
    tab.addEventListener('keydown', (event) => {
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
        : event.key === 'ArrowRight' ? (index + 1) % tabs.length
          : event.key === 'ArrowLeft' ? (index + tabs.length - 1) % tabs.length : null;
      if (next === null || !tabs[next]) return;
      event.preventDefault();
      setScannerView(views[next]);
      tabs[next].focus();
    });
  }
}

export function setScannerView(view = 'opps') {
  bindScannerTabKeys();
  const requestedView = String(view || 'opps').toLowerCase();
  const currentView = ['feeds', 'news'].includes(requestedView) ? requestedView : 'opps';
  const oppsBtn = document.getElementById('scannerTabOpps');
  const feedsBtn = document.getElementById('scannerTabFeeds');
  const newsBtn = document.getElementById('scannerTabNews');
  const oppsList = document.getElementById('scannerList');
  const tableHeader = document.getElementById('scannerTableHeader');
  const feedsList = document.getElementById('scannerFeedsList');
  const newsPanel = document.getElementById('scannerNewsPanel');

  for (const [button, name] of [[oppsBtn, 'opps'], [feedsBtn, 'feeds'], [newsBtn, 'news']]) {
    if (!button) continue;
    const selected = currentView === name;
    button.classList.toggle('active', selected);
    button.setAttribute('aria-selected', String(selected));
    button.tabIndex = selected ? 0 : -1;
  }

  if (oppsList) oppsList.style.display = currentView === 'opps' ? '' : 'none';
  if (tableHeader) tableHeader.style.display = currentView === 'opps' ? '' : 'none';
  if (feedsList) feedsList.style.display = currentView === 'feeds' ? '' : 'none';
  if (newsPanel) newsPanel.style.display = currentView === 'news' ? '' : 'none';

  if (currentView !== 'opps') hideScannerDetail();
  if (currentView === 'feeds') {
    import('./trades.js').then((m) => m.renderLiquidations?.()).catch?.(() => {});
    import('./mispricing.js').then((m) => m.renderMispricing?.()).catch?.(() => {});
  } else if (currentView === 'news') {
    renderSignalRadar();
  } else {
    renderScanner();
  }
}

if (typeof window !== 'undefined') {
  window.setScannerView = setScannerView;
}

export function scheduleScannerRender() {
  if (scannerRenderPending) return;
  scannerRenderPending = true;
  const render = () => {
    scannerRenderPending = false;
    renderScanner({ paint: AppState.ui.scannerPanelVisible
      && document.visibilityState !== 'hidden' });
  };
  const delay = Math.max(0, SCANNER_RENDER_INTERVAL_MS - (Date.now() - lastScannerRenderAt));
  // Animation frames can stop indefinitely in a background tab. A wall-clock
  // task keeps evaluations independent of painting while retaining the
  // existing one-evaluation-per-second bound.
  const timer = setTimeout(render, delay);
  timer?.unref?.();
}

subscribeHideList(scheduleScannerRender);
