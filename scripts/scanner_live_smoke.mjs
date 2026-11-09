#!/usr/bin/env node
// Read-only scanner smoke against an explicitly selected app origin.
import { writeFile } from 'node:fs/promises';
import { ensureCdpEndpoint, resolveCdpUrl } from './lib/cdp-browser.mjs';
import { CdpSession } from './lib/cdp-session.mjs';
import { SCANNER_REVISION } from '../web/src/services/scanner-source-policy.js';
import { normalizeWhalePositionGrowth } from '../web/src/services/whale-position-growth.js';

const app = process.env.PEZ_URL || 'http://127.0.0.1:5002';
const cdp = resolveCdpUrl();
const duration = Math.max(60_000, Number(process.env.PEZ_SCANNER_SMOKE_MS) || 180_000);
const reportPath = process.env.PEZ_SCANNER_SMOKE_REPORT;
const backgroundMs = Math.max(0, Number(process.env.PEZ_SCANNER_SMOKE_BACKGROUND_MS) || 0);
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const report = { app, durationMs: duration, backgroundMs, checks: [], samples: [], pageErrors: [], candleResponses: [], scannerObservationRequests: [], walletFrames: [] };
let session, target, backgroundTarget, lifecycle, hiddenAt = 0, restoredAt = 0;
const candleRequests = new Map();
const call = (method, params = {}) => session.call(method, params);
const evaluate = expression => session.evaluate(expression);
const check = (name, passed, detail) => report.checks.push({ name, passed: Boolean(passed), detail });
try {
  const readyDeadline = Date.now() + 300_000;
  while (!(await fetch(`${app}/readyz`).catch(() => ({ ok: false }))).ok) {
    if (Date.now() >= readyDeadline) throw new Error('Isolated backend did not become ready within five minutes');
    await sleep(5000);
  }
  lifecycle = await ensureCdpEndpoint(cdp);
  target = await (await fetch(`${cdp}/json/new?about:blank`, { method: 'PUT' })).json();
  session = await CdpSession.connect(target.webSocketDebuggerUrl);
  session.on('Runtime.exceptionThrown', params => {
    report.pageErrors.push(params.exceptionDetails.exception?.description || params.exceptionDetails.text);
  });
  session.on('Network.requestWillBeSent', params => {
    if (params.request.url.includes('/api/chart-candles')) {
      try {
        const body = JSON.parse(params.request.postData || '{}');
        candleRequests.set(params.requestId, { coin: body.coin, interval: body.interval, urgency: body.urgency });
      } catch { /* Diagnostics must not interrupt a browser event handler. */ }
    }
    if (params.request.url.includes('/api/scanner-observations')) {
      report.scannerObservationRequests.push(params.request.url);
    }
  });
  session.on('Network.responseReceived', params => {
    const response = params.response;
    if (response.url.includes('/api/chart-candles')) {
      report.candleResponses.push({ ...candleRequests.get(params.requestId), url: response.url, status: response.status, headers: response.headers });
      candleRequests.delete(params.requestId);
    }
  });
  session.on('Network.loadingFailed', params => {
    candleRequests.delete(params.requestId);
  });
  session.on('Network.webSocketFrameReceived', params => {
    try {
      const frame = JSON.parse(params.response.payloadData);
      if (frame.channel === 'whalePositions') report.walletFrames.push({ coin: frame.data.coin,
        revision: frame.data.revision, sampled: frame.data.sampledWallets, time: Date.now() });
    } catch { /* Other sockets can contain non-JSON frames. */ }
  });
  await call('Runtime.enable');
  await call('Network.enable');
  await call('Page.enable');
  await call('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.WebSocket = new Proxy(window.WebSocket, { construct(target, args) {
      const ws = Reflect.construct(target, args);
      if (String(args[0]).includes('/api/market-stream')) {
        window.__walletSmokeSocket = ws;
        window.__walletSmokeSources = new Map();
        ws.addEventListener('message', event => {
          if (window.__walletSmokeSocket !== ws) return;
          try {
            const frame = JSON.parse(event.data);
            if (frame.channel === 'whalePositions' && frame.data?.coin) {
              window.__walletSmokeSources.set(frame.data.coin, frame.data);
            }
          } catch { /* Other frames need no wallet interpretation. */ }
        });
      }
      return ws;
    } });` });
  await call('Page.navigate', { url: app });
  const end = Date.now() + duration;
  let woke = false;
  while (Date.now() < end) {
    if (!hiddenAt || restoredAt) {
      await call('Target.activateTarget', { targetId: target.id });
      await call('Page.bringToFront');
    }
    if (hiddenAt && !restoredAt && Date.now() - hiddenAt >= backgroundMs) {
      await call('Target.activateTarget', { targetId: target.id });
      await call('Page.bringToFront');
      restoredAt = Date.now();
    }
    await sleep(300);
    const sample = await evaluate(`(() => {
      const state = window.getScannerDebugState?.();
      if (!state) return null;
      return { time: Date.now(), bundle: document.querySelector('script[type="module"][src]')?.src,
        visible: document.visibilityState === 'visible', ...state, cards: [...document.querySelectorAll('#scannerList .scanner-card')].map(el => ({
        coin: el.dataset.arg, text: el.textContent, title: el.title,
        score: el._scannerOpp?.score, priority: el._scannerOpp?.rankingQuality?.priority,
        rankingStatus: el._scannerOpp?.rankingQuality?.status,
        statusText: el.querySelector('.scanner-card-status')?.textContent,
        archetype: el._scannerOpp?.archetype, evidenceKind: el._scannerOpp?.setupEvidence?.kind,
        readiness: el._scannerOpp?.dataReadiness, positionGrowth: el._scannerOpp?.whaleData?.positionGrowth
      })) };
    })()`);
    if (sample?.evaluations?.length) report.samples.push(sample);
    if (!woke && report.samples.length >= 3) {
      // Exercise the actual resume handlers without altering the wall clock or source data.
      await evaluate(`window.dispatchEvent(new PageTransitionEvent('pageshow', { persisted: true })); window.dispatchEvent(new Event('online')); document.dispatchEvent(new Event('visibilitychange')); true`);
      woke = true;
      if (backgroundMs > 0) {
        backgroundTarget = await (await fetch(`${cdp}/json/new?about:blank`, { method: 'PUT' })).json();
        await call('Target.activateTarget', { targetId: backgroundTarget.id });
        hiddenAt = Date.now();
      }
    }
    await sleep(10_000);
  }
  const last = report.samples.at(-1);
  report.pendingSources = last?.evaluations.filter(row => !row.candleEligibility.eligible)
    .map(row => ({ coin: row.coin, reason: row.candleEligibility.reason, verifiedAt: row.verifiedAt })) || [];
  check('scanner rendered', Boolean(last?.evaluations.length), last?.evaluations.length);
  check('visible scanner target', last?.visible === true);
  check('new build revision', last?.evaluations.every(row => row.revision === SCANNER_REVISION));
  check('verified source recovery', report.samples.some(sample => sample.hydration.total > 0
    && sample.hydration.ready >= Math.ceil(sample.hydration.total * 0.9)), report.samples.map(sample => sample.hydration));
  check('resume reevaluates scanner', woke && report.samples.some(sample => sample.renderedAt > report.samples[2].renderedAt));
  check('finite numeric scores', last?.evaluations.every(row => Number.isFinite(row.score) && row.score >= 0 && row.score <= 100));
  check('no unverified eligible source', report.samples.every(sample => sample.evaluations.every(row => !row.candleEligibility.eligible || row.verifiedAt > 0)));
  check('ranking metadata present on every rendered card', Boolean(last?.cards.length)
    && last.cards.every(card => Number.isInteger(card.priority) && card.priority >= 0 && card.priority <= 4));
  check('rendered evidence priorities and intensity ties are ordered', Boolean(last?.cards.length)
    && last.cards.every((card, i, cards) => i === 0 || cards[i - 1].priority > card.priority
      || (cards[i - 1].priority === card.priority && cards[i - 1].score >= card.score)),
    last?.cards.map(card => ({ coin: card.coin, priority: card.priority, score: card.score })));
  check('top-priority candidates have complete live core coverage', last?.cards.every(card => card.priority !== 4
    || (card.readiness?.requiredInputs === 5 && card.readiness?.availableInputs === 5
      && card.readiness?.isProvisional === false && card.rankingStatus === 'candidate')));
  const riskCards = last?.cards.filter(card => ['funding-pressure', 'cvd-oscillator-candidate'].includes(card.evidenceKind) || card.archetype === 'LIQ MAGNET') || [];
  check('funding-only, oscillator-distance and resting-pool hypotheses stay watch', riskCards.every(card => card.priority < 4
    && card.statusText === (card.priority === 0 ? 'HALTED' : 'WATCH')), { observed: riskCards.length });
  const cvdResponse = await fetch(`${app}/api/cvd-scan`, { method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ coins: (last?.cards || []).slice(0, 5).map(card => card.coin) }) });
  report.cvdResultContract = await cvdResponse.json();
  check('live CVD derived results have valid identities and computation ordering', cvdResponse.ok
    && report.cvdResultContract.readings?.length > 0
    && report.cvdResultContract.readings.every(reading => /^[a-f0-9]{64}$/.test(reading.resultId)
      && Number.isSafeInteger(reading.computedAtMs) && reading.computedAtMs > 0
      && Number.isFinite(reading.value) && Math.abs(reading.value) <= 1), report.cvdResultContract);
  const positionCards = last?.cards.filter(card => card.positionGrowth) || [];
  check('wallet-position metadata reaches scanner', positionCards.length > 0,
    positionCards.map(card => ({ coin: card.coin, status: card.positionGrowth.status,
      verified: card.positionGrowth.verifiedWallets, sampled: card.positionGrowth.sampledWallets,
      direction: card.positionGrowth.direction })));
  check('eligible wallet positions retain fresh bounded coverage', positionCards.some(card => card.positionGrowth.isEligible) && positionCards.every(({ positionGrowth: p }) => !p.isEligible
    || (p.verifiedWallets > 0 && p.verifiedWallets <= p.sampledWallets && p.sampledWallets <= 24
      && last.time - p.verifiedThroughMs <= 90000 && p.spanMs >= 30000
      && ['longAddedUsd', 'shortAddedUsd', 'longReducedUsd', 'shortReducedUsd'].every(key => Number.isFinite(p[key]) && p[key] >= 0)
      && ['longNetUsd', 'shortNetUsd'].every(key => Number.isFinite(p[key]))
      && (() => {
        const l = p.longNetUsd >= 50000 && p.longAddingWallets > 0 ? p.longNetUsd : 0;
        const s = p.shortNetUsd >= 50000 && p.shortAddingWallets > 0 ? p.shortNetUsd : 0;
        const direction = l > s * 1.25 ? 'long' : s > l * 1.25 ? 'short' : l > 0 || s > 0 ? 'mixed' : 'none';
        return p.direction === direction;
      })())));
  report.walletDetail = await evaluate(`(() => {
    const card = [...document.querySelectorAll('#scannerList .scanner-card')].find(c => c._scannerOpp?.whaleData?.positionGrowth?.isEligible);
    if (!card) return { passed: false, reason: 'No eligible wallet comparison' };
    card.click();
    const detail = document.getElementById('scannerDetailCard');
    const growth = card._scannerOpp.whaleData.positionGrowth;
    const text = detail?.textContent || '';
    const result = { coin: card.dataset.arg, status: growth.status, verified: growth.verifiedWallets,
      sampled: growth.sampledWallets, direction: growth.direction,
      changes: growth.changes?.length || 0,
      passed: detail?.hidden === false && getComputedStyle(detail).display !== 'none'
        && text.includes('Sampled wallet positions') && text.includes('Net sampled size change')
        && (!(growth.changes?.length) || text.includes('signed size')), text };
    detail?.querySelector('.scanner-detail-close')?.click();
    return result;
  })()`);
  check('wallet detail displays live net growth and sample coverage', report.walletDetail.passed, report.walletDetail);
  check('independent wallet frames reach the browser', report.walletFrames.length > 0, report.walletFrames.slice(-8));
  check('sampled exposure and concentration remain bounded', positionCards.some(card => card.positionGrowth.sample?.exposureWallets > 0)
    && positionCards.every(({ positionGrowth: growth }) => !growth.sample || (
      growth.sample.exposureWallets <= growth.sample.wallets.length && growth.sample.wallets.length <= 24
      && ['longExposureUsd', 'shortExposureUsd'].every(key => Number.isFinite(growth.sample[key]) && growth.sample[key] >= 0)
      && ['longLargestShare', 'shortLargestShare'].every(key => growth.sample[key] >= 0 && growth.sample[key] <= 1))));
  report.fullWalletDetail = await evaluate(`(() => {
    const root = [...document.querySelectorAll('#scannerList .scanner-card')].find(card => card._scannerOpp?.whaleData?.positionGrowth?.sample?.exposureWallets > 0);
    if (!root) return { passed: false };
    root.click();
    const detail = document.getElementById('scannerDetailCard');
    const sample = root._scannerOpp.whaleData.positionGrowth.sample;
    const list = detail?.querySelector('.whale-wallet-details');
    if (list) list.open = true;
    const inputs = [...(list?.querySelectorAll('input') || [])];
    return { passed: !detail?.hidden && detail?.textContent.includes('Current holdings')
      && inputs.length === sample.wallets.length && inputs.length > 0
      && inputs.every(input => input.readOnly && /^0x[a-f0-9]{40}$/.test(input.value)),
      coin: root.dataset.arg, rows: inputs.length, sampled: sample.wallets.length, exposure: sample.exposureWallets };
  })()`);
  check('full sampled-wallet detail exposes copyable addresses', report.fullWalletDetail.passed, report.fullWalletDetail);
  // Withhold only public trade messages from this isolated browser for 25s.
  // Backend discovery/polling and all other real feeds continue unchanged.
  await evaluate(`(() => {
    const ws = window.__walletSmokeSocket;
    if (!ws || !ws.onmessage) throw new Error('Market socket unavailable for independent-update probe');
    const original = ws.onmessage;
    window.__walletQuietProbe = { ws, original, dropped: 0, wallets: 0,
      before: Object.fromEntries([...document.querySelectorAll('#scannerList .scanner-card')].map(root => [root.dataset.arg, root._scannerOpp?.whaleData?.positionGrowth?.revision || 0])) };
    ws.onmessage = function(event) {
      const frame = JSON.parse(event.data);
      if (frame.channel === 'trades') { window.__walletQuietProbe.dropped++; return; }
      if (frame.channel === 'whalePositions') window.__walletQuietProbe.wallets++;
      return original.call(this, event);
    };
    return true;
  })()`);
  await sleep(25_000);
  report.quietWalletProbe = await evaluate(`(() => {
    const probe = window.__walletQuietProbe;
    probe.ws.onmessage = probe.original;
    const updated = [...document.querySelectorAll('#scannerList .scanner-card')].filter(root =>
      root._scannerOpp?.whaleData?.positionGrowth?.sample?.exposureWallets > 0
      && root._scannerOpp.whaleData.positionGrowth.revision > (probe.before[root.dataset.arg] || 0));
    return { passed: probe.dropped > 0 && probe.wallets > 0 && updated.length > 0,
      droppedTrades: probe.dropped, independentFrames: probe.wallets, updatedCoins: updated.map(root => root.dataset.arg),
      feedRows: document.querySelectorAll('#whaleWalletFeed [data-event-id]').length };
  })()`);
  check('wallet view updates while browser trade messages are withheld', report.quietWalletProbe.passed, report.quietWalletProbe);
  // A quiet sample can have no >=$50K transitions. Compare the live feed to
  // eligible source events, requiring exact IDs/order and the honest empty state.
  // Allow the normal render frame to catch up if a snapshot arrives during sampling.
  const feedDeadline = Date.now() + 2000;
  do {
    const feed = await evaluate(`({ now:Date.now(), sources:[...(window.__walletSmokeSources?.values() || [])],
      ids:[...document.querySelectorAll('#whaleWalletFeed [data-event-id]')].map(row=>row.dataset.eventId),
      emptyText:document.querySelector('#whaleWalletFeed .empty-state')?.textContent || '' })`);
    const events = new Map();
    for (const raw of feed.sources) {
      for (const event of normalizeWhalePositionGrowth(raw, feed.now, raw.coin)?.sample?.events || []) events.set(event.id, event);
    }
    const expected = [...events.values()].sort((a,b)=>b.toMs-a.toMs || a.id.localeCompare(b.id)).slice(0,50).map(event=>event.id);
    report.walletFeed = { sourceSnapshots:feed.sources.length, expectedIds:expected, renderedIds:feed.ids,
      transitionObservation:expected.length ? 'observed' : 'not-observed', emptyText:feed.emptyText,
      passed:feed.sources.length>0 && JSON.stringify(expected)===JSON.stringify(feed.ids)
        && (expected.length>0 || feed.emptyText.includes('No observed ≥$50K wallet transitions in the last 10m')) };
    if (report.walletFeed.passed) break;
    await sleep(100);
  } while (Date.now() < feedDeadline);
  check('wallet transition feed matches eligible live source events', report.walletFeed.passed, report.walletFeed);
  check('no page exceptions', report.pageErrors.length === 0, report.pageErrors);
  check('scanner observation capture retired', report.scannerObservationRequests.length === 0
    && !Object.hasOwn(last || {}, 'observation'), report.scannerObservationRequests);
  if (backgroundMs > 0) {
    const hidden = report.samples.filter(sample => !sample.visible && sample.time >= hiddenAt
      && (!restoredAt || sample.time < restoredAt));
    check('background scanner keeps evaluating', hidden.length >= 2
      && hidden.at(-1).renderedAt > hidden[0].renderedAt, hidden.map(sample => ({ time: sample.time, evaluatedAt: sample.renderedAt, hydration: sample.hydration })));
    check('real background tab restored', hidden.length > 0 && restoredAt > hiddenAt && last?.visible);
  }
  const proof = await evaluate(`(async () => {
    const now = Date.now();
    const response = await fetch('/api/chart-candles', { method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({coin:'BTC',interval:'4h',startTime:now-90*86400000,endTime:now}) });
    const rows = await response.json();
    return { status:response.status, rows:Array.isArray(rows)?rows.length:0,
      proof:JSON.parse(response.headers.get('X-PEZ-Candle-Provenance') || 'null'),
      maxAge:response.headers.get('X-PEZ-Candle-Max-Age'),liveMaxAge:response.headers.get('X-PEZ-Candle-Live-Max-Age') };
  })()`);
  check('visible candle proof', proof.status === 200 && proof.rows > 0 && proof.proof?.verifiedThroughMs > 0, proof);
  check('separate history and live policy', proof.maxAge === '900000' && proof.liveMaxAge === '120000');
} catch (error) {
  check('smoke completed', false, String(error.stack || error));
} finally {
  if (backgroundTarget) await fetch(`${cdp}/json/close/${backgroundTarget.id}`).catch(() => {});
  if (target) await fetch(`${cdp}/json/close/${target.id}`).catch(() => {});
  session?.close();
  await lifecycle?.cleanup();
  report.passed = report.checks.filter(row => row.passed).length;
  report.failed = report.checks.filter(row => !row.passed).length;
  if (reportPath) await writeFile(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log(JSON.stringify({ passed: report.passed, failed: report.failed, checks: report.checks, samples: report.samples.length }, null, 2));
  if (report.failed) process.exitCode = 1;
}
