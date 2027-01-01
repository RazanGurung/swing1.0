package research

import "strings"

// SnapshotSource names the published file (relative to the engine's reporting directory) that serves a route of a feature group, or "" when the
// route is served from a collection or per-item file. It exists so a release can prove, mechanically, that every registered route has a source.
func SnapshotSource(feature, section string) string {
	switch feature {
	case "rehabilitation":
		switch section {
		case "status", "summary", "learning", "incidents", "performance":
			return section + ".json"
		case "models", "candidates":
			return section + ".json"
		}
	case "weighting":
		if f, ok := weightingSections[section]; ok {
			return f
		}
		switch section {
		case "models", "policies":
			return section + ".json"
		}
		if strings.HasPrefix(section, "history/") {
			return section + ".json"
		}
	case "risk":
		if f, ok := riskSections[section]; ok {
			return f
		}
	case "execution":
		if f, ok := executionSections[section]; ok {
			return f
		}
	case "regime":
		if f, ok := regimeSections[section]; ok {
			return f
		}
	case "fusion":
		if f, ok := fusionSections[section]; ok {
			return f
		}
	case "leverage":
		if f, ok := leverageSections[section]; ok {
			return f
		}
	case "decision-evaluation":
		if f, ok := decisionEvaluationSections[section]; ok {
			return f
		}
	case "replay":
		if f, ok := replaySections[section]; ok {
			return f
		}
	case "promotion":
		if f, ok := promotionSections[section]; ok {
			return f
		}
	case "economics":
		if f, ok := economicsSections[section]; ok {
			return f
		}
	case "campaign":
		if f, ok := campaignSections[section]; ok {
			return f
		}
	case "release":
		if f, ok := releaseSections[section]; ok {
			return f
		}
	}
	return ""
}

// ReportingDirName is the default directory (under the parent of the research directory) of each engine's published reports.
var ReportingDirName = map[string]string{"rehabilitation": "rehabilitation", "weighting": "weighting", "risk": "risk-intelligence", "execution": "execution-intelligence", "regime": "regime", "fusion": "fusion", "leverage": "leverage-intelligence", "decision-evaluation": "decision-evaluation", "replay": "replay", "promotion": "promotion", "economics": "economics", "campaign": "campaign", "release": "release"}
