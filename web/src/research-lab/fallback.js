// Compatibility with a backend build that predates the topic endpoints (portfolios, central, hypothesis-engine, learning).
// The same allowlisted projection that internal/research/sections.go performs is applied to the existing /paper-trading
// response, so a freshly deployed web bundle works before the server binary is restarted. Parity with the Go
// implementation is asserted by tests against the real published payload.
export const SECTIONS = {
  portfolios: [
    ['pnl', 'assumptions/P&L in USD'], ['equity_usd', 'assumptions/equity_usd'], ['quotes', 'assumptions/quotes'], ['rules', 'assumptions/rules'], ['costs', 'assumptions/costs'],
    ['pending', 'assumptions/pending'], ['margin_monitor', 'assumptions/margin_monitor'], ['settlement_feed', 'assumptions/settlement_feed'], ['funding_history', 'assumptions/funding_history'],
    ['funding_total_usd', 'assumptions/funding_total_usd'], ['liquidations', 'assumptions/liquidations'], ['headline', 'assumptions/headline'], ['central_settlement', 'assumptions/Central settlement'],
    ['margin_accounting', 'assumptions/Margin accounting'], ['central_sizing', 'assumptions/Central sizing'], ['simulation', 'assumptions/simulation'], ['central', 'assumptions/Central'],
    ['open_positions', 'open_positions'], ['closed_trades', 'closed_trades'], ['abstentions', 'abstentions'], ['equity', 'equity'],
  ],
  central: [
    ['central', 'assumptions/Central'], ['decisions', 'assumptions/Central decisions'], ['sizing', 'assumptions/Central sizing'], ['settlement', 'assumptions/Central settlement'],
    ['knowledge', 'assumptions/Knowledge integration'], ['leverage_comparisons', 'assumptions/Completed leverage comparisons'], ['headline', 'assumptions/headline'],
    ['pending', 'assumptions/pending'], ['evaluation', 'intelligence_evaluation'],
  ],
  'hypothesis-engine': [['progress', 'hypothesis_progress']],
  learning: [['evaluation', 'intelligence_evaluation'], ['ml', 'ml_learning'], ['analytical', 'analytical_learning']],
};

function pick(root, path) {
  let cur = root;
  for (const part of path.split('/')) {
    if (cur === null || typeof cur !== 'object' || Array.isArray(cur) || !(part in cur)) return undefined;
    cur = cur[part];
  }
  return cur;
}

/** Same shape as the server's section response; absent paths stay absent (never defaulted). */
export function project(paperResp, section) {
  const spec = SECTIONS[section];
  if (!spec || !paperResp) return null;
  const data = {};
  for (const [name, path] of spec) {
    const v = pick(paperResp.data || {}, path);
    if (v !== undefined) data[name] = v;
  }
  data.real_execution_enabled = false;
  data.mode = 'research_only';
  return { api_version: paperResp.api_version, state: paperResp.state, message: paperResp.message, freshness: paperResp.freshness, data, __fallback: true };
}

export const FALLBACK_KEYS = { portfolios: 'portfolios', central: 'central', hyp: 'hypothesis-engine', learning: 'learning' };
