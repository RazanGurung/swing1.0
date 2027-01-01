import { getAccountState, getOpenPositionCount, getPositionExposure, getOpenPositions } from '../state/account-state.js';
import { getMaxLeverage } from '../state/coin-meta.js';
import { getDeployNotionalFraction } from './deploy-config.js';
import { getAccountMetrics } from './account-metrics.js';
import { toNumber } from '../utils/helpers.js';

export function getRiskSnapshot(accountState = getAccountState()) {
  const { accountValue, available, used, utilization } = getAccountMetrics(accountState);
  const exposure = getPositionExposure(accountState);
  const positionCount = getOpenPositionCount(accountState);

  return {
    accountValue,
    available,
    used,
    utilization,
    exposure,
    positionCount,
  };
}

export function evaluateOrderRisk({ coin, side, sizeUsd, playbook, price = 0, reduceOnly = false }) {
  if (!coin || !['buy', 'sell'].includes(side) || !Number.isFinite(sizeUsd) || sizeUsd <= 0) {
    return { allowed: false, mode: 'locked', message: 'Invalid order size or side.', cappedSizeUsd: 0 };
  }
  const snapshot = getRiskSnapshot();
  const existingPos = getOpenPositions().find((wrapper) => wrapper?.position?.coin === coin);
  const existingSide = existingPos ? (toNumber(existingPos.position.szi) > 0 ? 'buy' : 'sell') : null;
  const opposesExisting = existingSide && existingSide !== side;
  const positionSize = Math.abs(toNumber(existingPos?.position?.szi));
  const reducibleUsd = opposesExisting
    ? (Number.isFinite(price) && price > 0 ? positionSize * price : Math.abs(toNumber(existingPos?.position?.positionValue)))
    : 0;
  // A reverse ticket can close the old position and then open a new one.
  // Only the bounded close is exempt; its wire flag prevents a later fill
  // from reopening exposure after the position changes.
  const reducesExisting = opposesExisting && reducibleUsd > 0 && (reduceOnly || sizeUsd <= reducibleUsd);
  const entryUsd = Math.max(0, sizeUsd - reducibleUsd);
  const maxLeverage = Math.max(1, Number(getMaxLeverage(coin) || 25));
  const maxNotional = Math.max(0, snapshot.available) * maxLeverage;
  const riskMode = snapshot.utilization >= 0.9 ? 'locked' : snapshot.utilization >= 0.7 ? 'caution' : 'normal';
  const suggestedFraction = getDeployNotionalFraction(playbook || 'Pullback', riskMode);

  if (reducesExisting) {
    return {
      allowed: true,
      mode: 'reduce',
      message: 'Reduce/hedge action allowed',
      cappedSizeUsd: sizeUsd,
      reduceOnly: true,
    };
  }

  if (reduceOnly) {
    return { allowed: false, mode: 'locked', message: 'Reduce-only requires an opposing open position.', cappedSizeUsd: 0 };
  }

  if (getAccountState()?.riskSummaryFresh === false) {
    return { allowed: false, mode: 'locked', message: 'Account risk data is stale. Wait for a fresh account update.', cappedSizeUsd: 0 };
  }

  if (!(snapshot.accountValue > 0) && !(snapshot.available > 0)) {
    return {
      allowed: true,
      mode: 'unknown',
      message: '',
      cappedSizeUsd: sizeUsd,
    };
  }

  if (snapshot.utilization >= 0.9) {
    return {
      allowed: false,
      mode: 'locked',
      message: 'Risk locked: exposure already too high for new entries.',
      cappedSizeUsd: 0,
    };
  }

  if (snapshot.positionCount >= 5 && !existingPos) {
    return {
      allowed: false,
      mode: 'locked',
      message: 'Risk locked: maximum concurrent positions reached.',
      cappedSizeUsd: 0,
    };
  }

  if (maxNotional <= 0) {
    return {
      allowed: false,
      mode: 'locked',
      message: 'Risk locked: no leveraged buying power remains for new entries.',
      cappedSizeUsd: 0,
    };
  }

  if (playbook === 'Fade' && snapshot.utilization >= 0.7) {
    return {
      allowed: false,
      mode: 'caution',
      message: 'Fade setups are blocked while the account is in caution mode.',
      cappedSizeUsd: 0,
    };
  }

  if (entryUsd > maxNotional) {
    const cappedSizeUsd = Math.floor((reducibleUsd + maxNotional) * 100) / 100;
    if (!Number.isFinite(cappedSizeUsd) || cappedSizeUsd <= 0) {
      return { allowed: false, mode: 'locked', message: 'Risk locked: insufficient buying power.', cappedSizeUsd: 0 };
    }
    return {
      allowed: true,
      mode: riskMode,
      message: `Order capped by available leveraged buying power at $${cappedSizeUsd}.`,
      cappedSizeUsd,
    };
  }

  return {
    allowed: true,
    mode: riskMode,
    message: riskMode === 'caution'
      ? `Caution mode: deploy fits within remaining leveraged buying power at ${Math.round(suggestedFraction * 100)}%.`
      : 'Risk engine passed.',
    cappedSizeUsd: sizeUsd,
  };
}
