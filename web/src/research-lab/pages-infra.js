// Infrastructure pages: data coverage, collectors/workers, resources, independent verification.
import {
  esc, na, ABSENT, tile, tiles, sec, note, warn, info, empty, pill, table, bar, progress, staleNote, stateGate, healthPill,
} from './ui-kit.js';
import { humanize, isNum, fmtInt, fmtBytes, fmtAge, fmtDuration, NA } from './format.js';
import { renderSystem } from './render.js';
import { renderValidation } from './render-models.js';

const ago = (s) => (isNum(s) ? fmtAge(s) : NA);
const utcIso = (iso) => (iso ? `${String(iso).slice(0, 16).replace('T', ' ')} UTC` : NA);

function opsGate(ctx, what) {
  const r = ctx.api.ops;
  if (r?.__error) return empty(`${what} unavailable`, `${r.__error} The operations document is served by the newer backend build; the rest of the dashboard is unaffected.`);
  return stateGate(r, what);
}

/** Hour-by-hour heatmap. Cells: before collection started / missing / observed (intensity relative to the stream's own median). */
function heatmap(hourly, streams, nowMs) {
  const hours = [];
  const end = Math.floor(nowMs / 3600000) * 3600000;
  for (let i = 71; i >= 0; i -= 1) hours.push(end - i * 3600000);
  const names = streams.map((s) => s.stream);
  if (!names.length) return empty('No stream coverage published');
  const rows = names.map((name) => {
    const s = streams.find((x) => x.stream === name);
    const first = s?.earliest ? Date.parse(s.earliest) : Infinity;
    const map = new Map(hourly.filter((h) => h.stream === name).map((h) => [Date.parse(h.hour), h.received]));
    const vals = [...map.values()].sort((a, b) => a - b);
    const median = vals.length ? vals[Math.floor(vals.length / 2)] : 0;
    const cells = hours.map((h) => {
      if (h + 3600000 <= first) return `<i class="rl-hm rl-hm-before" title="${esc(utcIso(new Date(h).toISOString()))}: before collection started"></i>`;
      if (!map.has(h)) return `<i class="rl-hm rl-hm-miss" title="${esc(utcIso(new Date(h).toISOString()))}: no records received"></i>`;
      const v = map.get(h);
      const lvl = median ? (v >= median * 0.75 ? 3 : v >= median * 0.25 ? 2 : 1) : 3;
      return `<i class="rl-hm rl-hm-ok${lvl}" title="${esc(utcIso(new Date(h).toISOString()))}: ${esc(fmtInt(v))} records"></i>`;
    }).join('');
    return `<div class="rl-hm-row"><span class="rl-hm-name">${esc(name)}</span><span class="rl-hm-cells">${cells}</span></div>`;
  }).join('');
  return `<div class="rl-heatmap" role="img" aria-label="Hourly collection coverage, last 72 hours">${rows}</div>
    <div class="rl-legend"><span class="rl-leg"><i class="rl-hm rl-hm-before"></i>Before collection started</span><span class="rl-leg"><i class="rl-hm rl-hm-miss"></i>No records in the hour</span>
    <span class="rl-leg"><i class="rl-hm rl-hm-ok1"></i>Sparse</span><span class="rl-leg"><i class="rl-hm rl-hm-ok2"></i>Moderate</span><span class="rl-leg"><i class="rl-hm rl-hm-ok3"></i>Typical</span></div>`;
}

export function coverage(ctx) {
  const gate = opsGate(ctx, 'data coverage');
  if (gate) return gate;
  const o = ctx.api.ops.data;
  const a = o.market_archive || {};
  const c = o.candles || {};
  const h = o.history || {};
  const streamRows = (a.streams || []).map((s) => ({ ...s, fresh: s.event_driven ? 'event-driven' : isNum(s.age_seconds) ? (s.age_seconds < 120 ? 'fresh' : s.age_seconds < 900 ? 'delayed' : 'stale') : 'unknown' }));
  const inventory = [
    ['Historical candles (BTC, ETH)', h.state === 'ok' ? `${h.series.length} series; backfill ${h.series.filter((s) => s.status === 'gap').length ? 'has open gaps' : 'complete'}` : null, h.state === 'ok' ? 'connected' : 'unavailable'],
    ['Prospective 4h candles', c.state === 'ok' ? `${(c.candles || []).map((x) => `${x.symbol} ${x.records}`).join(', ')} observed` : null, c.state === 'ok' ? 'connected' : 'unavailable'],
    ['Order books', streamRows.filter((s) => s.stream.startsWith('books_')).map((s) => `${s.stream.slice(6)} ${fmtInt(s.received)}`).join(', ') || null, streamRows.some((s) => s.stream.startsWith('books_')) ? 'connected' : 'unavailable'],
    ['Trades', streamRows.filter((s) => s.stream.startsWith('trades_')).map((s) => `${s.stream.slice(7)} ${fmtInt(s.received)}`).join(', ') || null, streamRows.some((s) => s.stream.startsWith('trades_')) ? 'connected' : 'unavailable'],
    ['Liquidations', streamRows.filter((s) => s.stream.startsWith('liquidations_')).map((s) => `${s.stream.slice(13)} ${fmtInt(s.received)}`).join(', ') || null, streamRows.some((s) => s.stream.startsWith('liquidations_')) ? 'connected' : 'unavailable'],
    ['Open interest, funding rate, mark price', (c.perps || []).map((x) => `${x.symbol} ${fmtInt(x.records)} snapshots`).join(', ') || null, (c.perps || []).length ? 'connected' : 'unavailable'],
    ['Settled funding / oracle prices', 'Collected by the paper feed for simulations; coverage counts are not published', 'partial'],
    ['News and macroeconomic releases', (a.feeds || []).map((f) => f.feed).join(', ') || null, (a.feeds || []).length ? 'connected' : 'unavailable'],
  ].map(([source, detail, state]) => ({ source, detail, state }));
  return `${staleNote(ctx.api.ops, 'Operations data')}
    ${tiles([tile('Archive heartbeat', esc(ago(a.heartbeat?.age_seconds)), a.heartbeat?.age_seconds != null ? 'since the last write' : 'No heartbeat published', isNum(a.heartbeat?.age_seconds) && a.heartbeat.age_seconds > 300 ? 'warn' : 'neutral'),
      tile('Archive streams', esc(String(streamRows.length)), 'Books, trades, liquidations'), tile('Candle series observed', esc(String((c.candles || []).length)), '4h, prospective'),
      tile('History series with open gaps', esc(String((h.series || []).filter((s) => s.status === 'gap').length)), `of ${(h.series || []).length} timeframes`, (h.series || []).some((s) => s.status === 'gap') ? 'warn' : 'neutral')])}
    ${sec('Source inventory', table({ id: 'inv', rows: inventory, cols: [{ key: 'source', label: 'Source' }, { key: 'detail', label: 'What is recorded', fmt: (r) => (r.detail ? esc(r.detail) : na(ABSENT.unavailable)) },
      { key: 'state', label: 'Status', fmt: (r) => pill(humanize(r.state), r.state === 'connected' ? 'active' : r.state === 'partial' ? 'warn' : 'neutral') }] }), 'A source is “connected” only when records were actually received. Planned sources that do not appear here are not connected.')}
    ${sec('Hourly collection coverage · last 72 hours', heatmap(a.hourly || [], streamRows, ctx.now), 'Shows whether any records arrived in each hour. It cannot prove completeness, because the expected count per hour is not published. The provider does not backfill these streams.')}
    ${sec('Market archive streams', table({ id: 'streams', rows: streamRows, emptyText: 'No archive streams.', cols: [
      { key: 'stream', label: 'Stream' }, { key: 'earliest', label: 'Earliest (UTC)', fmt: (r) => esc(utcIso(r.earliest)) }, { key: 'latest_observation', label: 'Latest observation', fmt: (r) => esc(utcIso(r.latest_observation)) },
      { key: 'latest_source', label: 'Latest source time', fmt: (r) => esc(utcIso(r.latest_source)) },
      { key: 'received', label: 'Records received', num: true, fmt: (r) => esc(fmtInt(r.received)) }, { key: 'unique_saved', label: 'Unique saved', num: true, fmt: (r) => esc(fmtInt(r.unique_saved)) },
      { key: 'duplicates', label: 'Duplicates', num: true, fmt: (r) => esc(fmtInt(r.duplicates)) }, { key: 'active_minutes', label: 'Active minutes', num: true },
      { key: 'age_seconds', label: 'Freshness', num: true, fmt: (r) => `${r.event_driven ? pill('Event-driven', 'neutral', 'No fixed interval: a quiet period is not a fault') : healthPill(r.fresh)} ${esc(ago(r.age_seconds))}`, sort: (r) => r.age_seconds },
      { key: 'expected_interval', label: 'Expected interval' }] }), 'Missing intervals: use the heatmap. Per-stream gap counts and error counts are not published by the archive.')}
    ${sec('Prospective candles and derivatives snapshots', table({ id: 'cand', rows: [...(c.candles || []).map((x) => ({ ...x, kind: `${x.symbol} ${x.timeframe} candles` })), ...(c.perps || []).map((x) => ({ ...x, kind: `${x.symbol} OI / funding / mark`, latest_open: x.latest_source, earliest_open: x.earliest_source }))],
      emptyText: 'No candle observations.', cols: [{ key: 'kind', label: 'Series' }, { key: 'records', label: 'Records', num: true, fmt: (r) => esc(fmtInt(r.records)) }, { key: 'earliest_open', label: 'Earliest (UTC)', fmt: (r) => esc(utcIso(r.earliest_open)) },
        { key: 'latest_open', label: 'Latest (UTC)', fmt: (r) => esc(utcIso(r.latest_open)) }, { key: 'latest_observation', label: 'Latest observed', fmt: (r) => esc(utcIso(r.latest_observation)) },
        { key: 'age_seconds', label: 'Observed ago', num: true, fmt: (r) => esc(ago(r.age_seconds)), sort: (r) => r.age_seconds }] }),
      'Observed time is when JEV first recorded the value. Late observations (after the 30-minute window) are counted by the research engines, not here.')}
    ${sec('Historical candle backfill', h.state === 'ok' ? table({ id: 'hist', rows: h.series, cols: [{ key: 'series', label: 'Series' }, { key: 'total', label: 'Candles', num: true, fmt: (r) => esc(fmtInt(r.total)) },
      { key: 'start', label: 'From (UTC)', fmt: (r) => esc(utcIso(r.start)) }, { key: 'through', label: 'Through (UTC)', fmt: (r) => esc(utcIso(r.through)) }, { key: 'missing', label: 'Missing', num: true, fmt: (r) => esc(fmtInt(r.missing)) },
      { key: 'within_grace', label: 'Within grace', num: true }, { key: 'open_ranges', label: 'Open gaps', num: true },
      { key: 'status', label: 'Status', fmt: (r) => pill(humanize(r.status), r.status === 'gap' ? 'warn' : 'neutral') }] }) : empty('History status unavailable', h.message || ''),
      h.state === 'ok' ? `Backfill status as of ${utcIso(h.at)}. “Within grace” bars are recent and expected to arrive; they are not yet counted as failures.` : '')}
    ${sec('External feeds', table({ id: 'feeds', rows: a.feeds || [], emptyText: 'No feeds.', cols: [{ key: 'feed', label: 'Feed' }, { key: 'last_attempt', label: 'Last attempt', fmt: (r) => esc(utcIso(r.last_attempt)) },
      { key: 'last_success', label: 'Last success', fmt: (r) => esc(utcIso(r.last_success)) }, { key: 'age_seconds', label: 'Success ago', num: true, fmt: (r) => esc(ago(r.age_seconds)), sort: (r) => r.age_seconds }, { key: 'error', label: 'Last error', fmt: (r) => esc(r.error || 'none') }] }))}`;
}

export function workers(ctx) {
  const gate = opsGate(ctx, 'worker health');
  if (gate) return gate;
  const w = ctx.api.ops.data.workers || {};
  const items = w.items || [];
  const counts = (s) => items.filter((x) => x.state === s).length;
  return `${staleNote(ctx.api.ops, 'Worker health')}
    ${tiles([tile('Workers scheduled', esc(String(items.length)), 'From the user crontab'), tile('Healthy or running', esc(String(counts('healthy') + counts('running'))), '', 'active'),
      tile('Delayed or stale', esc(String(counts('delayed') + counts('stale'))), '', counts('delayed') + counts('stale') ? 'warn' : 'neutral'), tile('Failed', esc(String(counts('failed'))), '', counts('failed') ? 'bad' : 'neutral'),
      tile('Unknown', esc(String(counts('unknown'))), 'No observable heartbeat')])}
    ${sec('Workers', table({ id: 'workers', rows: items, emptyText: 'No workers found.', cols: [
      { key: 'name', label: 'Worker' }, { key: 'state', label: 'Status', fmt: (r) => healthPill(r.state), sort: (r) => r.state }, { key: 'schedule', label: 'Schedule' },
      { key: 'last_started_at', label: 'Last execution', fmt: (r) => esc(utcIso(r.last_started_at || r.state_updated_at)), title: 'Journal start time; falls back to state-file modification (labelled in the explanation)' },
      { key: 'last_success_at', label: 'Last success', fmt: (r) => esc(utcIso(r.last_success_at)) }, { key: 'next_execution', label: 'Next execution', fmt: (r) => esc(utcIso(r.next_execution)) },
      { key: 'last_error', label: 'Last error', fmt: (r) => (r.last_error ? esc(`${utcIso(r.last_error.at)} · ${r.last_error.message}`) : esc('none recorded')) },
      { key: 'explanation', label: 'Why this status' }] }),
      `${w.note || ''} Runtime, CPU and memory per run are not recorded by the workers. “Next execution” is derived from the cron schedule and does not predict success.`)}`;
}

export function resources(ctx) {
  const gate = opsGate(ctx, 'resource data');
  const r = ctx.api.ops?.data?.resources;
  const legacy = ctx.api.resources || ctx.api.sources ? renderSystem(ctx.api.resources, ctx.api.sources, ctx.api.status) : '';
  if (gate && !legacy) return gate;
  const parts = [];
  if (!gate && r) {
    const mem = r.memory || {};
    const disk = r.disk || {};
    parts.push(`${tiles([tile('Load average (1/5/15 min)', esc(r.load ? `${r.load['1m']} / ${r.load['5m']} / ${r.load['15m']}` : NA), r.load ? `${r.load.cpus} logical CPUs` : ''),
      tile('Memory used', esc(`${fmtBytes(mem.used_bytes)} / ${fmtBytes(mem.total_bytes)}`), `${fmtBytes(mem.available_bytes)} available${mem.swap_total_bytes ? ` · swap ${fmtBytes(mem.swap_used_bytes)}` : ''}`),
      tile('Disk used', esc(`${fmtBytes(disk.used_bytes)} / ${fmtBytes(disk.total_bytes)}`), `${fmtBytes(disk.free_bytes)} free`)])}
      ${mem.total_bytes ? `<div class="rl-prog-row"><span>Memory</span>${bar(mem.used_bytes / mem.total_bytes, 'Memory used')}<span class="rl-dim">${esc(((mem.used_bytes / mem.total_bytes) * 100).toFixed(0))}%</span></div>` : ''}
      ${disk.total_bytes ? `<div class="rl-prog-row"><span>Disk</span>${bar(disk.used_bytes / disk.total_bytes, 'Disk used')}<span class="rl-dim">${esc(((disk.used_bytes / disk.total_bytes) * 100).toFixed(0))}%</span></div>` : ''}
      ${sec('Research data storage (state directories)', table({ id: 'store', rows: r.storage || [], cols: [{ key: 'label', label: 'Store' }, { key: 'bytes', label: 'Size', num: true, fmt: (x) => (isNum(x.bytes) ? esc(fmtBytes(x.bytes)) : na(ABSENT.unavailable)), sort: (x) => x.bytes }] }),
        'Top-level file sizes only. GPU and per-process CPU or memory are not collected here.')}`);
  }
  return `${staleNote(ctx.api.ops)}${parts.join('')}${legacy ? sec('Research service, Ollama and data sources', legacy) : ''}`;
}

export function verify(ctx) {
  const gate = opsGate(ctx, 'verification status');
  if (gate) return gate;
  const t = ctx.api.ops.data.track_a || {};
  const w = ctx.api.ops.data.workers?.items || [];
  const unhealthy = w.filter((x) => ['failed', 'stale', 'delayed'].includes(x.state));
  const learn = ctx.api.learning?.data;
  const verdicts = [
    ['Intelligence performance (adaptive vs frozen)', learn?.evaluation?.assessment?.verdict || null],
    ['Directional ML improvement', learn?.ml?.items?.some((x) => x.last?.verdict) ? 'Review recorded' : (learn?.ml ? 'Baseline only / insufficient evidence' : null)],
    ['Analytical model improvement', learn?.analytical?.items?.some((x) => x.last?.verdict) ? 'Review recorded' : (learn?.analytical ? 'Baseline only / insufficient evidence' : null)],
    ['Autonomous model development', ABSENT.engine],
  ];
  return `${staleNote(ctx.api.ops, 'Verification status')}
    ${sec('Track A · seven-day hands-off verification', t.state === 'ok' ? `${tiles([
      tile('Status', esc(humanize(t.status)), t.compromised ? 'COMPROMISED' : 'Window not compromised', t.compromised ? 'bad' : 'neutral'),
      tile('Observation start', esc(utcIso(t.start))), tile('Observation end', esc(utcIso(t.end))),
      tile('Elapsed', esc(isNum(t.elapsed_fraction) ? `${(t.elapsed_fraction * 100).toFixed(1)}%` : NA), isNum(t.seconds_remaining) ? `${fmtDuration(t.seconds_remaining)} remaining` : ''),
      tile('Checks passed', esc(fmtInt(t.checks?.ok)), Object.entries(t.checks || {}).filter(([k]) => k !== 'ok').map(([k, v]) => `${v} ${k}`).join(' · ') || 'No failed checks'),
      tile('Integrity violations', esc(fmtInt((t.integrity_errors || []).length + (t.latest?.changed_files || []).length)), 'Trial errors + changed protected files', ((t.integrity_errors || []).length + (t.latest?.changed_files || []).length) ? 'bad' : 'neutral'),
      tile('Recorded interventions', esc(fmtInt(t.recorded_interventions))), tile('Longest gap between checks', esc(fmtDuration(t.longest_check_gap_seconds)), 'Verification outages show as long gaps'),
      tile('Protected files', esc(fmtInt(t.protected_files)), 'Hash-monitored'), tile('Last check', esc(utcIso(t.latest?.checked_at)), `State: ${t.latest?.state || NA}`)])}
      ${bar(t.elapsed_fraction, 'Track A elapsed')}<div class="rl-note">${esc(t.note)} Final verdict: ${t.status === 'finalized' ? 'see the verifier’s final report.' : 'not available until the window closes.'}</div>` : empty('Track A status unavailable', t.message || ''),
      'Track A is independent of Central Intelligence and of the model evaluation windows below. Nothing on this dashboard writes to or changes the verification process.')}
    ${sec('Is JEV improving on its own, without human intervention?', `${table({ id: 'auto', rows: verdicts.map(([k, v]) => ({ k, v })), cols: [{ key: 'k', label: 'Evidence stream' }, { key: 'v', label: 'Current reading', fmt: (r) => (r.v ? pill(r.v, 'neutral') : na(ABSENT.notConnected)) }] })}
      ${tiles([tile('Workers running autonomously', esc(`${w.length - unhealthy.length} of ${w.length}`), unhealthy.length ? `${unhealthy.map((x) => x.name).join(', ')} need attention` : 'No worker is failed, stale or delayed', unhealthy.length ? 'warn' : 'neutral'),
        tile('Manual interventions', esc(fmtInt(t.recorded_interventions)), 'Only those recorded in the verifier'), tile('Configuration drift', esc(fmtInt((t.latest?.changed_files || []).length)), 'Changed protected files at the last check')])}`,
      'Autonomy cannot be proven from outputs alone. The verdict column shows what each independent evaluator currently reports; most read “insufficient evidence” because no review window has completed.')}
    ${sec('Independent frozen-model validation (separate from Track A)', renderValidation(ctx.api.validation, ctx.now))}`;
}
