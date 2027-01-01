// Integration completion classification for every connection in architecture.js (c01-c40).
//
// This is a DESIGN classification, written from source reading. It says what kind of connection each one is and what, at minimum, would complete it. It never says a connection is working
// in production: that comes from runtime evidence in the publications (see architecture.js) and, for anything newly written, only from an independent verification run.
//
// Classes
//   COMPLETE_EXISTING               producer, consumer and contract all exist in source
//   OBSERVABILITY_ONLY              the connection exists to explain or compare; it is not meant to change a decision
//   CONFIGURED_AWAITING_EVIDENCE    complete in source; its effect cannot be judged until the evidence floor is met
//   IMPLEMENTED_DISABLED            implemented in source, off by default
//   PARTIALLY_CONNECTED             some stages exist; a named stage is missing
//   MISSING_CONSUMER / MISSING_PRODUCER / MISSING_CONTRACT   the named side does not exist in source
//   UNEXERCISED                     complete in source but never observed to run on real evidence
//   NOT_REQUIRED_BY_DESIGN          deliberately absent

export const LOOP_CLASSES = ['COMPLETE_EXISTING', 'OBSERVABILITY_ONLY', 'CONFIGURED_AWAITING_EVIDENCE', 'IMPLEMENTED_DISABLED', 'PARTIALLY_CONNECTED', 'MISSING_CONSUMER', 'MISSING_PRODUCER', 'MISSING_CONTRACT', 'UNEXERCISED', 'NOT_REQUIRED_BY_DESIGN'];

const done = (contract, verify) => ({ cls: 'COMPLETE_EXISTING', contract, missing: 'none', owner: '-', change: 'none', activation: 'already active in source', verify: verify || 'runtime evidence in the publication' });

// id -> { cls, contract, missing, owner, change, activation, verify }
export const LOOP = {
  c01: done('market archive rows read by each forecaster'),
  c02: done('4-hour candle store read by the regime engine'),
  c03: done('canonical archive read by the replay engine'),
  c04: done('hypothesis storage read by the knowledge policy builder'),
  c05: done('registered model records evaluated by rehabilitation'),
  c06: { cls: 'OBSERVABILITY_ONLY', contract: 'rehabilitation context attached to a weighting explanation', missing: 'by design the context does not change a weight', owner: 'weighting-lab', change: 'none; a weighting use of rehabilitation would be a separate, validated change', activation: 'explanatory only', verify: 'weighting integration report' },
  c07: done('forecast members recorded per decision'),
  c08: { cls: 'CONFIGURED_AWAITING_EVIDENCE', contract: 'champion weights read per decision', missing: 'weights are used only when an eligible champion exists; otherwise a conservative baseline', owner: 'weighting-lab', change: 'none; evidence-dependent', activation: 'already active in source', verify: 'per-decision usage rows (used vs fallback)' },
  c09: done('regime classification read per decision', 'per-decision usage rows'),
  c10: done('knowledge policy veto read per decision (fail-open when missing or stale)', 'per-decision usage rows'),
  c11: done('rehabilitation factor read in the weighting stage', 'per-decision usage rows'),
  c12: { cls: 'IMPLEMENTED_DISABLED', contract: 'reasoning-layer research notes; advisory annotation only', missing: 'no reference from the decision path, by design', owner: 'fusion-lab/reasoning_*.py', change: 'document the modes and the no-authority boundary; do not connect to the decision path', activation: 'DETERMINISTIC_ONLY unless an operator enables a model mode', verify: 'reasoning accountability records' },
  c13: { cls: 'IMPLEMENTED_DISABLED', contract: 'expected-value parameters (is_economics_params)', missing: 'default off; deployed Fusion may not contain it', owner: 'fusion-lab/pipeline.py', change: 'none in source; deployment port is a Codex decision', activation: 'off by default', verify: 'economics integration consumer' },
  c14: { cls: 'NOT_REQUIRED_BY_DESIGN', contract: 'none', missing: 'Fusion prices each alternative itself; risk has no economics reader', owner: '-', change: 'none; adding it would duplicate Fusion\u2019s own pricing', activation: '-', verify: '-' },
  c15: done('risk cap on leverage (may only lower the cap)', 'per-decision usage rows'),
  c16: { cls: 'MISSING_CONSUMER', contract: 'leverage-lab publishes scenario evidence; no Fusion reader', missing: 'no module in fusion-lab reads leverage research', owner: 'fusion-lab (challenger only)', change: 'a shadow-only challenger that reads a validated leverage policy, with the existing fallback on missing or stale advice', activation: 'off by default; shadow only', verify: 'matched-opportunity comparison against the unchanged baseline' },
  c17: done('entry and exit policy read before a decision', 'per-decision usage rows'),
  c18: { cls: 'COMPLETE_EXISTING', contract: 'trade written to the paper portfolio', missing: 'none; whether it has run depends on evidence', owner: '-', change: 'none', activation: 'already active in source', verify: 'executed-trade records' },
  c19: done('every no-trade decision recorded with its reason', 'rejection records'),
  c20: done('executed outcomes read by Decision Evaluation (read-only)'),
  c21: done('rejected outcomes read by Decision Evaluation (read-only)'),
  c22: { cls: 'OBSERVABILITY_ONLY', contract: 'Central portfolio as a frozen benchmark', missing: 'none; a benchmark, not an input', owner: '-', change: 'none', activation: 'already active in source', verify: 'benchmark comparison' },
  c23: done('patterns become research questions'),
  c24: done('questions become proposals with explicit lineage'),
  c25: { cls: 'PARTIALLY_CONNECTED', contract: 'experiment request (research-lifecycle-v1) routed to an existing capability', missing: 'a request whose capability does not exist is closed as MISSING_CAPABILITY and the route is not reported back to the question', owner: 'promotion-lab evolution/autonomy.py', change: 'report the routing outcome and the decision effect on the question; reuse the existing CAPABILITY map', activation: 'off unless the autonomy flag exists', verify: 'decision-effect records per experiment' },
  c26: { cls: 'MISSING_CONTRACT', contract: 'no published hand-off between a completed replay and a shadow candidate', missing: 'states between replay completed and shadow collecting are not defined as a contract', owner: 'promotion-lab evolution/contract.py', change: 'a derived, read-only handoff state map over existing states; historical success is never prospective evidence', activation: 'derived view; no activation', verify: 'the handoff state appears on the candidate' },
  c27: done('challenger and ablation portfolios compared by the evaluator'),
  c28: { cls: 'CONFIGURED_AWAITING_EVIDENCE', contract: 'validated results read by the promotion controller', missing: 'no candidate has yet met the evidence floors', owner: '-', change: 'none; evidence-dependent', activation: 'observe-only', verify: 'promotion decisions' },
  c29: { cls: 'IMPLEMENTED_DISABLED', contract: 'promotion and rollback consumed by Fusion (receiver)', missing: 'promotion mode is observe-only', owner: 'promotion-lab / fusion-lab receiver', change: 'none; no automatic promotion is enabled', activation: 'OBSERVE_ONLY', verify: 'receiver consume and rollback records' },
  c30: { cls: 'PARTIALLY_CONNECTED', contract: 'retained findings stored by the promotion controller', missing: 'stored is not delivered, read or applied: no consumer receipt is recorded', owner: 'promotion-lab evolution/knowledge.py', change: 'route each finding to its intended consumer and record a receipt for each stage (stored, available, delivered, read, applied)', activation: 'receipts are passive; nothing changes a decision', verify: 'consumption receipts' },
  c31: { cls: 'IMPLEMENTED_DISABLED', contract: 'SPECIALIST_FEEDBACK intake into rehabilitation', missing: 'identity mapping and dispositions were incomplete; off unless the operator flag exists; deployed rehabilitation may not contain the module', owner: 'rehabilitation-lab/evolution/feedback.py', change: 'explicit identity mapping with roles; refuse ambiguous routing; record a disposition per feedback item', activation: 'configuration/specialist_feedback.enabled', verify: 'feedback intake and consumption records' },
  c32: done('regime classification consumed by weighting'),
  c33: done('proposals read by the promotion controller'),
  c34: done('replay evidence read by the promotion controller'),
  c35: done('depth evidence read by the promotion controller'),
  c36: done('Fusion database and code read read-only by the promotion controller'),
  c37: done('leverage scenarios read by Decision Evaluation when Fusion replay is missing'),
  c38: { cls: 'OBSERVABILITY_ONLY', contract: 'Central decision and outcome as context', missing: 'none; context and comparison only', owner: '-', change: 'none', activation: 'already active in source', verify: 'central view' },
  c39: done('paired replay records reference questions and experiment requests'),
  c40: { cls: 'MISSING_CONTRACT', contract: 'no defined transfer from a retained finding to the active knowledge policy', missing: 'the two knowledge systems are separate; transfer needs a validated, reviewed step', owner: 'promotion-lab / knowledge-lab', change: 'a reviewed hand-off recorded as a receipt; nothing is transferred automatically', activation: 'off', verify: 'receipt of review and application' },
};

export const loopOf = (id) => LOOP[id] || null;

/** Count of connections by class, for the dashboard and the completion matrix. */
export function loopSummary(ids) {
  const out = {};
  for (const id of ids) { const c = (LOOP[id] || {}).cls || 'UNCLASSIFIED'; out[c] = (out[c] || 0) + 1; }
  return out;
}

/** The plain-language observability label that combines what the publications show (`status`, from architecture.js) with the design class. The two are different kinds of evidence, so when they
 *  disagree the label says what is blocking rather than picking the more flattering one. It is a reading, not a measurement. */
export function labelOf(status, cls) {
  if (status === 'CONSUMPTION_CONFIRMED') return 'CONNECTED_AND_CONSUMED';
  if (status === 'SHADOW_ONLY') return 'SHADOW_ONLY';
  if (status === 'DISCONNECTED') return 'DISCONNECTED';
  if (status === 'AVAILABLE_UNCONFIRMED') return 'AVAILABLE_NOT_APPLIED';
  if (status === 'STALE_INPUT') return 'AVAILABLE_NOT_REACHED';
  if (cls === 'OBSERVABILITY_ONLY') return 'CONTEXT_ONLY';
  if (cls === 'IMPLEMENTED_DISABLED') return 'CONFIGURED_DISABLED';
  if (cls === 'CONFIGURED_AWAITING_EVIDENCE') return 'WAITING_FOR_QUALIFICATION';
  if (cls === 'MISSING_CONSUMER' || cls === 'MISSING_CONTRACT' || cls === 'MISSING_PRODUCER') return 'BLOCKED_BY_MISSING_CAPABILITY';
  if (cls === 'UNEXERCISED') return 'UNEXERCISED';
  if (status === 'CONFIGURED' || cls === 'COMPLETE_EXISTING') return 'CONNECTED_NO_ACTIVE_OUTPUT';
  return 'UNKNOWN';
}
