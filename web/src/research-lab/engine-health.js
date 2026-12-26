// Execution evidence for a research engine, interpreted honestly from what it published.
//
// An engine publishes its snapshot while a run is still in progress, so the exported "last attempt" can read RUNNING even though that run finished
// moments later. A snapshot can never prove that anything is running now, and a timer calendar is a calculation, not a reading from systemd.
// This module keeps the separate facts apart instead of collapsing them into one reassuring or alarming word.
import { isNum, NA } from './format.js';
import { esc, na, ABSENT, utc, info } from './ui-kit.js';

// An engine tick is bounded (the longest is five minutes); a snapshot older than this cannot support a claim that a run is in progress.
const MAX_RUN_SECONDS = 600;

const lower = (s) => String(s || '').toLowerCase();

/**
 * @param {object} engine the published `engine` object of a summary/status snapshot
 * @param {object} fresh the API `freshness` object ({generated_at, age_seconds, stale})
 * @returns the separate facts plus one plain-language interpretation of the last attempt.
 */
export function runEvidence(engine, fresh) {
  const e = engine || {};
  const age = isNum(fresh?.age_seconds) ? fresh.age_seconds : null;
  const status = e.last_attempt_status ? String(e.last_attempt_status).toUpperCase() : null;
  const out = {
    lastCompleted: e.last_success || null,
    lastAttempted: e.last_attempt || null,
    attemptStatus: status,
    snapshotAt: fresh?.generated_at || null,
    snapshotAgeSeconds: age,
    snapshotStale: !!fresh?.stale,
    nextExpected: e.next_expected?.at || null,
    nextDerived: !!e.next_expected?.derived_from,
    nextBasis: e.next_expected?.derived_from || null,
    interpretation: '',
    tone: 'neutral',
  };
  if (!status) {
    out.interpretation = out.lastCompleted ? 'No attempt status was published.' : 'The engine has not published any execution evidence yet.';
    return out;
  }
  if (status === 'RUNNING') {
    if (age === null) out.interpretation = 'This snapshot was published while a run was recorded as in progress. Its final status is not part of the snapshot, and whether a run is active now is not known.';
    else if (age > MAX_RUN_SECONDS) out.interpretation = 'This snapshot was published while a run was recorded as in progress, but it is too old to show that anything is running now. The last completed run is the reliable evidence.';
    else out.interpretation = 'This snapshot was published during a run, so that run’s own final status is not in it. The next snapshot will record how it ended.';
    out.tone = out.snapshotStale ? 'warn' : 'neutral';
    return out;
  }
  const text = {
    COMPLETED: 'The last attempt completed.', DEFERRED: 'The last attempt was deferred by the shared resource guard; nothing was run.',
    FAILED: 'The last attempt failed.', ABANDONED: 'The last attempt was interrupted and later closed by recovery.',
  }[status];
  out.interpretation = text || `The last attempt ended as ${lower(status).replace(/_/g, ' ')}.`;
  out.tone = status === 'FAILED' || status === 'ABANDONED' ? 'warn' : 'neutral';
  return out;
}

const at = (v) => (v ? esc(utc(v)) : na(ABSENT.awaiting));

/** The execution-evidence block shown on every engine health page: separate facts, each with its own source. */
export function execEvidenceFacts(engine, fresh) {
  const x = runEvidence(engine, fresh);
  const next = x.nextExpected
    ? `${at(x.nextExpected)} <span class="rl-dim">${x.nextDerived ? `derived from the timer calendar${x.nextBasis ? ` (${esc(x.nextBasis)})` : ''}; not read from systemd` : 'published by the engine'}</span>`
    : na(ABSENT.unavailable, 'The engine did not publish an expected next run');
  return `<div class="rl-facts">
    <div><span class="rl-dim">Last completed run</span> ${at(x.lastCompleted)}</div>
    <div><span class="rl-dim">Last attempted run</span> ${at(x.lastAttempted)}${x.attemptStatus ? ` <span class="rl-dim">recorded as ${esc(String(x.attemptStatus).toLowerCase())}</span>` : ''}</div>
    <div><span class="rl-dim">Snapshot published</span> ${at(x.snapshotAt)}</div>
    <div><span class="rl-dim">Next expected run</span> ${next}</div></div>${info(x.interpretation || NA)}`;
}
