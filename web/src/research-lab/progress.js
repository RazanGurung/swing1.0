import { escapeHtml as esc } from '../utils/html.js';
import { fmtDateTime, fmtNum } from './format.js';

const gap = v => v == null ? 'insufficient data' : (v > 0 ? '+' : '') + fmtNum(v, 2) + ' pp';
const counts = x => esc(x.events) + '/5 events · ' + esc(x.controls) + '/20 controls';
export function overview(report) {
  if (!report) return '<div class="rl-note">Independent test progress unavailable. Original hypothesis records are shown below.</div>';
  const stale = Date.now() - Date.parse(report.generated) > 12 * 60000;
  return `<div class="rl-metrics">${[['Historical tests',report.tests],['Linked proposals',report.links],['Derived corrections',report.corrected],['New forward observations',report.observations]].map(([k,v])=>`<div class="rl-metric"><div>${k}</div><strong>${esc(v)}</strong></div>`).join('')}</div>
  <div class="rl-note">${stale?'STALE · ':''}Independent study updated ${esc(fmtDateTime(report.generated))}. Original status badges belong to Track A. Historical differences are exploratory and do not change trading decisions.</div>`;
}
export function badge(p) {
  if (!p) return '';
  if (!p.history) return `<span class="rl-tag">${esc(p.state)}</span>`;
  return `<span class="rl-tag">${esc(p.test)} · ${p.correction?'corrected · ':''}backtested · ${esc(p.state)} · ${esc(p.forward.events)}/20 events · ${esc(p.forward.controls)}/80 controls</span>`;
}
export function details(p) {
  if (!p) return '';
  if (p.pilot) return '<div class="rl-note">Track A · 24h pilot<br>'+Object.entries(p.pilot).map(([k,v])=>esc(k)+' · '+counts(v)).join('<br>')+'</div>';
  if (!p.history) return '<div class="rl-note">'+esc(p.reason)+'</div>';
  const h=p.history, s=p.spec, f=p.forward, v=p.validation;
  const meter=(label,n,d)=>`<div>${label} <progress max="${d}" value="${Math.min(n,d)}"></progress> ${esc(n)} / ${d}</div>`;
  return `<section class="rl-sec"><div class="rl-sec-title">Independent study · ${esc(p.test)}</div>
    <strong>${esc(s.coin)} ${esc(s.direction)} · ${esc(s.hours)}h · ${esc(s.metric.replaceAll('_',' '))} · ${esc(p.expected)}</strong>
    ${p.correction?'<p>'+esc(p.correction)+' Original claim retained below.</p>':''}
    <p>Track A · ${esc(p.track.replaceAll('_',' '))}${p.track_counts?' · '+counts(p.track_counts):''}
    ${p.shared.length?' · Shared measurement with '+esc(p.shared.join(', ')):''}</p>
    <strong>Historical backtest · ${esc(h.first.slice(0,10))} to ${esc(h.end.slice(0,10))} UTC (exclusive)</strong>
    <p>${esc(h.candles)} candles · ${esc(h.events)} triggers · ${esc(h.controls)} controls<br>
    Trigger minus control · ${gap(h.delta)} · First half ${gap(h.early.delta)} · Second half ${gap(h.late.delta)}</p>
    <strong>Forward validation · ${esc(p.state)}</strong>
    ${meter('Events',f.events,20)}${meter('Controls',f.controls,80)}
    <p>Since ${esc(fmtDateTime(p.started))} · ${esc(p.eligible)} eligible before overlap and cohort filtering.
    ${v?'Two-sided p = '+esc(v.p)+' · threshold '+esc(v.alpha)+' · cohort differences '+v.cohort_deltas.map(gap).join(' / '):
      'Waiting for '+(20-f.events)+' events and '+(80-f.controls)+' controls in two non-overlapping cohorts.'}</p>
    <div class="rl-note">4h candles moving at least 2% on 1.5× the previous 20-candle median volume versus same-direction non-triggers. Differences in percentage points, before costs. Statistical evidence assumes exchangeability within cohorts.</div></section>`;
}
