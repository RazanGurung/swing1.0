// Research Lab controller: a read-only dashboard over /api/research/*.
//
// Efficiency rules (the host is a small laptop):
//  - nothing runs while the workspace is closed or the page is hidden;
//  - one request round at a time (never overlapping), always abortable;
//  - only the status plus the active tab's data are fetched per tick;
//  - the DOM is touched only when the published data actually changed;
//  - activity is fetched incrementally with after_seq.
// The module is loaded lazily on first open, so it adds nothing to startup.

import { apiGet as defaultApiGet } from '../services/api.js';
import {
  TABS, renderOverview, renderActivity, renderHypotheses, renderExperiments, renderFindings,
  renderModels, renderPerformance, renderPaper, renderSystem, emptyState,
} from './render.js';
import {
  renderModelOverview, renderModelList, renderModelDetail, renderMLEngine, renderValidation, renderImprovement, modelToolbar,
} from './render-models.js';
import { fmtAge, fmtTimeOnly } from './format.js';
import { escapeHtml as esc } from '../utils/html.js';

export const POLL_INTERVAL_MS = 15000;
import { evaluation } from './evaluation.js';
import { mlLearning } from './ml-learning.js';
import { analyticalLearning } from './analytical-learning.js';
const PAGE_SIZE = 25;
const ACTIVITY_PAGE = 50;
const ACTIVITY_CAP = 500; // bound client memory for long sessions

const LIST_TABS = {
  hypotheses: { path: '/api/research/hypotheses', render: renderHypotheses },
  experiments: { path: '/api/research/experiments', render: renderExperiments },
  findings: { path: '/api/research/findings', render: renderFindings },
  models: { path: '/api/research/model-evaluations', render: (resp) => renderModels(resp) },
};

const STATUS_OPTIONS = {
  hypotheses: ['proposed', 'testing', 'supported', 'rejected', 'inconclusive', 'retired'],
  experiments: ['pending', 'running', 'completed', 'failed', 'inconclusive', 'cancelled'],
  findings: ['validated', 'inconclusive', 'rejected', 'unverified'],
};
const KIND_OPTIONS = ['supported_finding', 'rejected_finding', 'contradictory_evidence', 'limitation',
  'unresolved_question', 'failed_method', 'historical_conclusion', 'recommendation'];
const ACTIVITY_STATUS = ['started', 'succeeded', 'failed', 'warning', 'info'];
const REGISTRY_TABS = {
  mlengine: { path: '/api/research/ml-engine', key: 'mlengine', render: renderMLEngine },
  validation: { path: '/api/research/model-validation', key: 'validation', render: renderValidation },
  improvement: { path: '/api/research/model-improvement', key: 'improvement', render: renderImprovement },
};
const MODEL_PAGE = 25;
const PRED_PAGE = 25;

function qs(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== '' && v != null) u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : '';
}

function select(name, label, options, value) {
  return `<label class="rl-field"><span>${esc(label)}</span><select data-rl-filter="${esc(name)}">
    <option value="">All</option>${options.map((o) => `<option value="${esc(o)}" ${o === value ? 'selected' : ''}>${esc(o.replaceAll('_', ' '))}</option>`).join('')}</select></label>`;
}

function textInput(name, label, value, placeholder) {
  return `<label class="rl-field rl-grow"><span>${esc(label)}</span><input type="search" data-rl-filter="${esc(name)}" value="${esc(value)}" placeholder="${esc(placeholder)}" maxlength="200" autocomplete="off" spellcheck="false"></label>`;
}

export function createResearchLab({
  doc = document,
  apiGet = defaultApiGet,
  now = () => Date.now(),
  setIntervalFn = (fn, ms) => setInterval(fn, ms),
  clearIntervalFn = (id) => clearInterval(id),
} = {}) {
  const $ = (id) => doc.getElementById(id);
  const state = {
    open: false,
    tab: 'overview',
    status: null,
    activity: { resp: null, items: [], latestSeq: 0, nextBeforeSeq: null, filters: { status: '', run_id: '' } },
    lists: {
      hypotheses: { resp: null, offset: 0, filters: { q: '', status: '' } },
      experiments: { resp: null, offset: 0, filters: { q: '', status: '' } },
      findings: { resp: null, offset: 0, filters: { q: '', status: '', kind: '' } },
      models: { resp: null, offset: 0, filters: { q: '' } },
    },
    analytical: {
      summary: null, resp: null, offset: 0, selected: null, detail: null, section: 'identity', preds: { resp: null, offset: 0 },
      filters: { q: '', family: '', lifecycle: '', asset: '', timeframe: '', evaluation_type: '', trend: '', validation_stage: '', data_available: '', sort: '' },
    },
    mlengine: null,
    validation: null,
    improvement: null,
    performance: null,
    paper: null,
    system: { resources: null, sources: null },
    error: null,
    lastOkAt: null,
    openIds: new Set(),
  };
  let pollTimer = null;
  let tickTimer = null;
  let controller = null;
  let inFlight = false;
  let debounce = null;
  let lastPanelSig = '';
  let lastToolbarKey = '';
  let bound = false;

  // ---------- fetching ----------

  async function fetchTab(signal) {
    const tab = state.tab;
    if (tab === 'activity') {
      const a = state.activity;
      const base = { limit: ACTIVITY_PAGE, status: a.filters.status, run_id: a.filters.run_id };
      const incremental = a.latestSeq > 0 && a.resp && a.resp.state === 'ok';
      const resp = await apiGet(`/api/research/activity${qs(incremental ? { ...base, after_seq: a.latestSeq } : base)}`, { signal });
      resp.__fetchedAt = now();
      if (incremental) {
        if (resp.items.length) a.items = [...resp.items, ...a.items].slice(0, ACTIVITY_CAP);
        a.resp = { ...resp, items: a.items };
      } else {
        a.items = resp.items || [];
        a.nextBeforeSeq = resp.next_before_seq ?? null;
        a.resp = resp;
      }
      if (resp.latest_seq) a.latestSeq = Math.max(a.latestSeq, resp.latest_seq);
      return;
    }
    if (LIST_TABS[tab]) {
      const l = state.lists[tab];
      const params = { limit: PAGE_SIZE, offset: l.offset, ...l.filters };
      const resp = await apiGet(`${LIST_TABS[tab].path}${qs(params)}`, { signal });
      resp.__fetchedAt = now();
      if (tab === 'hypotheses') {
        try {
          const extra = await apiGet('/api/research/paper-trading', { signal });
          resp.independent = extra?.data?.hypothesis_progress ?? null;
        } catch (err) {
          if (signal?.aborted) throw err;
          resp.independent = null;
        }
      }
      l.resp = resp;
      return;
    }
    if (tab === 'analytical') {
      const a = state.analytical;
      if (a.selected) {
        const id = encodeURIComponent(a.selected);
        const detail = await apiGet(`/api/research/analytical-models/${id}`, { signal });
        detail.__fetchedAt = now();
        a.detail = detail;
        if (a.preds.resp) {
          const p = await apiGet(`/api/research/analytical-models/${id}/predictions${qs({ limit: PRED_PAGE, offset: a.preds.offset })}`, { signal });
          p.__fetchedAt = now();
          a.preds.resp = p;
        }
      } else {
        const filters = { ...a.filters };
        const [summary, list] = await Promise.all([
          apiGet('/api/research/analytical-models/summary', { signal }),
          apiGet(`/api/research/analytical-models${qs({ limit: MODEL_PAGE, offset: a.offset, ...filters })}`, { signal }),
        ]);
        summary.__fetchedAt = now();
        list.__fetchedAt = now();
        a.summary = summary;
        a.resp = list;
      }
      return;
    }
    if (REGISTRY_TABS[tab]) {
      const r = await apiGet(REGISTRY_TABS[tab].path, { signal });
      r.__fetchedAt = now();
      state[REGISTRY_TABS[tab].key] = r;
      return;
    }
    if (tab === 'performance') {
      state.performance = await apiGet('/api/research/performance', { signal });
      state.performance.__fetchedAt = now();
    } else if (tab === 'paper' || tab === 'intelligence' || tab === 'analearn' || tab === 'mllearning') {
      state.paper = await apiGet('/api/research/paper-trading', { signal });
      state.paper.__fetchedAt = now();
    } else if (tab === 'system') {
      const [r, s] = await Promise.all([
        apiGet('/api/research/resources', { signal }),
        apiGet('/api/research/data-sources', { signal }),
      ]);
      r.__fetchedAt = now();
      state.system = { resources: r, sources: s };
    }
  }

  /** One refresh round. `force` aborts a round already in flight (user action). */
  async function refresh({ force = false } = {}) {
    if (!state.open) return;
    if (inFlight) {
      if (!force) return; // never overlap polling requests
      controller?.abort();
    }
    controller = new AbortController();
    const { signal } = controller;
    const myController = controller;
    inFlight = true;
    try {
      const status = await apiGet('/api/research/status', { signal });
      status.__fetchedAt = now();
      state.status = status;
      await fetchTab(signal);
      state.error = null;
      state.lastOkAt = now();
    } catch (err) {
      if (signal.aborted || err?.name === 'AbortError') return;
      state.error = err?.status === 401
        ? 'Not authorized. Enter the API token when prompted, then reopen the Research Lab.'
        : 'Cannot reach the JEV backend. Showing the last data received.';
    } finally {
      if (controller === myController) inFlight = false;
    }
    if (state.open) render();
  }

  // ---------- rendering ----------

  function toolbarHtml() {
    const t = state.tab;
    if (t === 'activity') {
      const f = state.activity.filters;
      return select('status', 'Status', ACTIVITY_STATUS, f.status) + textInput('run_id', 'Run ID', f.run_id, 'run identifier');
    }
    if (t === 'findings') {
      const f = state.lists.findings.filters;
      return textInput('q', 'Search', f.q, 'id, title or summary')
        + select('status', 'Validation', STATUS_OPTIONS.findings, f.status) + select('kind', 'Kind', KIND_OPTIONS, f.kind);
    }
    if (t === 'hypotheses' || t === 'experiments') {
      const f = state.lists[t].filters;
      return textInput('q', 'Search', f.q, 'id or title') + select('status', 'Status', STATUS_OPTIONS[t], f.status);
    }
    if (t === 'models') return textInput('q', 'Search', state.lists.models.filters.q, 'model or benchmark');
    if (t === 'analytical' && !state.analytical.selected) return modelToolbar(state.analytical.filters, state.analytical.summary?.data?.families || []);
    return '';
  }

  function panelHtml() {
    const t = state.tab;
    switch (t) {
      case 'overview': return renderOverview(state.status, now());
      case 'activity': return renderActivity(state.activity);
      case 'hypotheses': return renderHypotheses(state.lists.hypotheses.resp ?? null, state.openIds) || '';
      case 'experiments': return renderExperiments(state.lists.experiments.resp ?? null, state.openIds);
      case 'findings': return renderFindings(state.lists.findings.resp ?? null, state.openIds);
      case 'models': return renderModels(state.lists.models.resp);
      case 'analytical': {
        const a = state.analytical;
        if (a.selected) return renderModelDetail(a.detail, a.section, a.preds);
        return renderModelOverview(a.summary) + renderModelList(a.resp, a.selected);
      }
      case 'mlengine': return renderMLEngine(state.mlengine);
      case 'validation': return renderValidation(state.validation);
      case 'improvement': return renderImprovement(state.improvement);
      case 'performance': return renderPerformance(state.performance);
      case 'intelligence': return evaluation(state.paper, now());
      case 'mllearning': return mlLearning(state.paper, now());
      case 'analearn': return analyticalLearning(state.paper, now());
      case 'paper': return renderPaper(state.paper);
      case 'system': return renderSystem(state.system.resources, state.system.sources, state.status);
      default: return emptyState('Unknown view');
    }
  }

  function signature() {
    // Exclude per-fetch timestamps so unchanged data never re-renders.
    return JSON.stringify([state.tab, state.error, state.status, state.activity.resp, state.activity.items.length,
      state.lists[state.tab]?.resp, state.performance, state.paper, state.system, [...state.openIds],
      state.analytical, state.mlengine, state.validation, state.improvement],
    (k, v) => (k === '__fetchedAt' || k === 'age_seconds' ? undefined : v));
  }

  function renderListPanelGuard(resp, tab) {
    return LIST_TABS[tab] && !resp ? emptyState('Loading…') : null;
  }

  function render({ forceToolbar = false } = {}) {
    const panel = $('rlPanel');
    if (!panel) return;
    renderHeader();
    // Rebuild the toolbar only when its shape changes, so typing in a filter box is never interrupted.
    const toolbarKey = `${state.tab}|${state.analytical.selected || ''}|${state.analytical.summary?.data?.families?.length || 0}`;
    if (forceToolbar || toolbarKey !== lastToolbarKey) {
      lastToolbarKey = toolbarKey;
      const tb = $('rlToolbar');
      if (tb) tb.innerHTML = toolbarHtml();
    }
    const sig = signature();
    if (sig === lastPanelSig && !forceToolbar) return;
    lastPanelSig = sig;
    const guard = renderListPanelGuard(state.lists[state.tab]?.resp, state.tab);
    panel.innerHTML = (state.error ? `<div class="rl-warnbox">${esc(state.error)}</div>` : '') + (guard ?? panelHtml());
  }

  function renderHeader() {
    const el = $('rlFreshness');
    if (!el) return;
    const f = state.status?.freshness;
    const checked = state.lastOkAt ? fmtTimeOnly(new Date(state.lastOkAt).toISOString()) : null;
    let text = 'Waiting for data…';
    let cls = '';
    if (checked) {
      const age = f?.generated_at && typeof f.age_seconds === 'number'
        ? f.age_seconds + Math.max(0, (now() - state.status.__fetchedAt) / 1000) : null;
      const stale = !!f?.stale || !!state.error;
      text = `Checked ${checked}` + (age !== null ? ` · published ${fmtAge(age)} ago` : '') + (stale ? ' · stale' : '');
      cls = stale ? 'rl-warn' : '';
    }
    el.textContent = text;
    el.className = `rl-fresh ${cls}`;
  }

  function renderTabs() {
    const nav = $('rlTabs');
    if (!nav) return;
    nav.innerHTML = TABS.map(([id, label]) =>
      `<button type="button" role="tab" class="rl-tab ${id === state.tab ? 'active' : ''}" data-rl-tab="${id}" aria-selected="${id === state.tab}" tabindex="${id === state.tab ? 0 : -1}">${esc(label)}</button>`).join('');
  }

  // ---------- interaction ----------

  function setTab(tab) {
    if (!TABS.some(([id]) => id === tab) || tab === state.tab) return;
    state.tab = tab;
    lastPanelSig = '';
    renderTabs();
    render({ forceToolbar: true });
    refresh({ force: true });
  }

  function openModel(id) {
    const a = state.analytical;
    a.selected = id;
    a.section = 'identity';
    a.detail = null;
    a.preds = { resp: null, offset: 0 };
    lastPanelSig = '';
    if (state.tab !== 'analytical') { setTab('analytical'); return; }
    render({ forceToolbar: true });
    refresh({ force: true });
  }

  function closeModel() {
    const a = state.analytical;
    a.selected = null;
    a.detail = null;
    a.preds = { resp: null, offset: 0 };
    lastPanelSig = '';
    render({ forceToolbar: true });
    refresh({ force: true });
  }

  function onClick(e) {
    const t = e.target.closest?.('[data-rl-tab],[data-rl-page],[data-rl-more],[data-rl-model],[data-rl-back],[data-rl-dsec],[data-rl-load-preds]');
    if (!t) return;
    if (t.tagName === 'A') e.preventDefault();
    if (t.dataset.rlTab) return setTab(t.dataset.rlTab);
    if (t.dataset.rlModel) return openModel(t.dataset.rlModel);
    if (t.dataset.rlBack) return closeModel();
    if (t.dataset.rlDsec) {
      state.analytical.section = t.dataset.rlDsec;
      lastPanelSig = '';
      render();
      return;
    }
    if (t.dataset.rlLoadPreds) {
      state.analytical.preds = { resp: { state: 'loading', items: [] }, offset: 0 };
      refresh({ force: true });
      return;
    }
    if (t.dataset.rlPage && state.tab === 'analytical') {
      const a = state.analytical;
      const target = a.selected ? a.preds : a;
      const page = (a.selected ? a.preds.resp : a.resp)?.page;
      if (!page) return;
      target.offset = t.dataset.rlPage === 'next' ? (page.next_offset ?? target.offset) : Math.max(0, target.offset - page.limit);
      refresh({ force: true });
      return;
    }
    if (t.dataset.rlPage) {
      const l = state.lists[state.tab];
      if (!l?.resp) return;
      const page = l.resp.page;
      l.offset = t.dataset.rlPage === 'next' ? (page.next_offset ?? l.offset) : Math.max(0, l.offset - page.limit);
      refresh({ force: true });
      return;
    }
    if (t.dataset.rlMore === 'activity') loadOlderActivity();
  }

  async function loadOlderActivity() {
    const a = state.activity;
    if (!a.nextBeforeSeq) return;
    try {
      const resp = await apiGet(`/api/research/activity${qs({ limit: ACTIVITY_PAGE, status: a.filters.status, run_id: a.filters.run_id, before_seq: a.nextBeforeSeq })}`);
      a.items = [...a.items, ...(resp.items || [])];
      a.nextBeforeSeq = resp.next_before_seq ?? null;
      a.resp = { ...a.resp, items: a.items, window_truncated: resp.window_truncated };
      render();
    } catch {
      state.error = 'Could not load older events.';
      render();
    }
  }

  function onFilter(e) {
    const el = e.target.closest?.('[data-rl-filter]');
    if (!el) return;
    const apply = () => {
      const name = el.dataset.rlFilter;
      if (state.tab === 'activity') {
        state.activity.filters[name] = el.value.trim();
        Object.assign(state.activity, { latestSeq: 0, items: [], resp: null, nextBeforeSeq: null });
      } else if (state.tab === 'analytical') {
        state.analytical.filters[name] = el.value.trim();
        state.analytical.offset = 0;
      } else if (state.lists[state.tab]) {
        state.lists[state.tab].filters[name] = el.value.trim();
        state.lists[state.tab].offset = 0;
      }
      lastPanelSig = '';
      refresh({ force: true });
    };
    clearTimeout(debounce);
    if (el.tagName === 'SELECT') apply(); else debounce = setTimeout(apply, 300);
  }

  function onToggle(e) {
    const d = e.target;
    if (!d?.classList?.contains('rl-card')) return;
    const id = d.dataset.rid;
    if (d.open) state.openIds.add(id); else state.openIds.delete(id);
    lastPanelSig = signature(); // already reflected in the DOM; avoid a re-render that would reset focus
  }

  function onKey(e) {
    if (!state.open) return;
    if (e.key === 'Escape') { close(); return; }
    const row = e.target.closest?.('tr[data-rl-model]');
    if (row && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openModel(row.dataset.rlModel); return; }
    const tab = e.target.closest?.('[data-rl-tab]');
    if (tab && (e.key === 'ArrowRight' || e.key === 'ArrowLeft')) {
      const ids = TABS.map(([id]) => id);
      const i = ids.indexOf(state.tab);
      const next = ids[(i + (e.key === 'ArrowRight' ? 1 : ids.length - 1)) % ids.length];
      setTab(next);
      $('rlTabs')?.querySelector(`[data-rl-tab="${next}"]`)?.focus();
    }
  }

  function onVisibility() {
    if (!state.open) return;
    if (doc.hidden) stopTimers(); else { startTimers(); refresh({ force: true }); }
  }

  // ---------- lifecycle ----------

  function startTimers() {
    stopTimers();
    pollTimer = setIntervalFn(() => { if (!doc.hidden) refresh(); }, POLL_INTERVAL_MS);
    tickTimer = setIntervalFn(() => { if (!doc.hidden) renderHeader(); }, 5000);
  }

  function stopTimers() {
    if (pollTimer !== null) clearIntervalFn(pollTimer);
    if (tickTimer !== null) clearIntervalFn(tickTimer);
    pollTimer = tickTimer = null;
  }

  function bind() {
    if (bound) return;
    const root = $('researchLab');
    if (!root) return;
    bound = true;
    root.addEventListener('click', onClick);
    root.addEventListener('input', onFilter);
    root.addEventListener('change', onFilter);
    root.addEventListener('toggle', onToggle, true);
    root.addEventListener('keydown', onKey);
    doc.addEventListener('visibilitychange', onVisibility);
  }

  function open() {
    const root = $('researchLab');
    if (!root) return false;
    bind();
    state.open = true;
    root.hidden = false;
    root.setAttribute('aria-hidden', 'false');
    doc.body.classList.add('rl-open');
    $('researchLabBtn')?.setAttribute('aria-expanded', 'true');
    renderTabs();
    lastPanelSig = '';
    render({ forceToolbar: true });
    if (!doc.hidden) startTimers();
    refresh({ force: true });
    $('rlClose')?.focus();
    return true;
  }

  function close() {
    const root = $('researchLab');
    state.open = false;
    stopTimers();
    controller?.abort();
    inFlight = false;
    clearTimeout(debounce);
    if (root) { root.hidden = true; root.setAttribute('aria-hidden', 'true'); }
    doc.body.classList.remove('rl-open');
    const btn = $('researchLabBtn');
    btn?.setAttribute('aria-expanded', 'false');
    btn?.focus?.();
  }

  function toggle() { return state.open ? close() : open(); }

  return { open, close, toggle, refresh, state, _setTab: setTab };
}

let singleton = null;
export function getResearchLab() {
  if (!singleton) singleton = createResearchLab();
  return singleton;
}
