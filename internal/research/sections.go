package research

import "strings"

// Sections organize the published paper_trading.json supplements into topic documents. They are strict
// allowlists: only the named paths are copied, under stable output names, so the browser never receives
// unrelated keys. Nothing is computed here and nothing can place an order.
var paperSections = map[string][][2]string{
	"portfolios": {
		{"pnl", "assumptions/P&L in USD"}, {"equity_usd", "assumptions/equity_usd"}, {"quotes", "assumptions/quotes"}, {"rules", "assumptions/rules"},
		{"costs", "assumptions/costs"}, {"pending", "assumptions/pending"}, {"margin_monitor", "assumptions/margin_monitor"},
		{"settlement_feed", "assumptions/settlement_feed"}, {"funding_history", "assumptions/funding_history"},
		{"funding_total_usd", "assumptions/funding_total_usd"}, {"liquidations", "assumptions/liquidations"}, {"headline", "assumptions/headline"},
		{"central_settlement", "assumptions/Central settlement"}, {"margin_accounting", "assumptions/Margin accounting"},
		{"central_sizing", "assumptions/Central sizing"}, {"simulation", "assumptions/simulation"}, {"central", "assumptions/Central"},
		{"open_positions", "open_positions"}, {"closed_trades", "closed_trades"}, {"abstentions", "abstentions"}, {"equity", "equity"},
	},
	"central": {
		{"central", "assumptions/Central"}, {"decisions", "assumptions/Central decisions"}, {"sizing", "assumptions/Central sizing"},
		{"settlement", "assumptions/Central settlement"}, {"knowledge", "assumptions/Knowledge integration"},
		{"leverage_comparisons", "assumptions/Completed leverage comparisons"}, {"headline", "assumptions/headline"},
		{"pending", "assumptions/pending"}, {"evaluation", "intelligence_evaluation"},
	},
	"hypothesis-engine": {{"progress", "hypothesis_progress"}},
	"learning": {
		{"evaluation", "intelligence_evaluation"}, {"ml", "ml_learning"}, {"analytical", "analytical_learning"},
	},
}

func pick(root map[string]any, path string) (any, bool) {
	var cur any = root
	for _, part := range strings.Split(path, "/") {
		m, ok := cur.(map[string]any)
		if !ok {
			return nil, false
		}
		cur, ok = m[part]
		if !ok {
			return nil, false
		}
	}
	return cur, true
}

// PaperSection serves one allowlisted projection of the published paper-trading research data.
// Missing paths are simply absent (never defaulted to zero). Execution flags are pinned like /paper-trading.
func (s *Service) PaperSection(name string) (ObjectResponse, error) {
	spec, ok := paperSections[name]
	if !ok {
		return ObjectResponse{}, badQuery("unknown section")
	}
	res := s.load(filePaper, false, nil)
	out := ObjectResponse{APIVersion: APIVersion, State: res.state, Message: res.message, Freshness: s.freshnessOf(res), Data: map[string]any{}}
	if res.snap != nil {
		for _, p := range spec {
			if v, ok := pick(res.snap.Data, p[1]); ok {
				out.Data[p[0]] = v
			}
		}
	}
	out.Data["real_execution_enabled"] = false
	out.Data["mode"] = "research_only"
	return out, nil
}

// Ops serves the exporter's operations document (workers, data coverage, verification status, host resources).
func (s *Service) Ops() ObjectResponse { return s.registryObject("ops.json", nil) }
