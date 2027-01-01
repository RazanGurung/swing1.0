package config

import (
	"fmt"
	"net"
	"os"
	"strconv"
	"strings"
)

type Config struct {
	Port              string
	BindAddress       string
	MainnetURL        string
	TestnetURL        string
	ServeWeb          bool
	AllowedOrigins    []string
	WebAPIBaseURL     string
	BotStateFile      string
	XNewsMirrorBase   string
	XNewsAccounts     []string
	NewsExtraRSSFeeds []string
	BskyNewsAccounts  []string
	APIToken          string
	// QuickNodeWsURL is a QuickNode HyperCore /hypercore/ws endpoint (incl. token).
	// When set, the server streams market-wide liquidations from it (ground truth
	// via the fills `liquidation` field). Empty => the feed stays dormant and the
	// LIQS panel shows own-account liquidations only.
	QuickNodeWsURL       string
	QuickNodeMinNotional float64

	// Research Lab (read-only). Disabled unless PEZ_RESEARCH_ENABLED is true.
	// See docs/RESEARCH_LAB.md for the publisher contract.
	ResearchEnabled      bool
	ResearchDir          string
	ResearchStaleSeconds int
	// ResearchOllamaURL is an optional loopback Ollama base URL used only for a
	// server-side reachability probe. The browser never talks to Ollama.
	ResearchOllamaURL string
	// ResearchRegistryDir is where the analytical model registry exporter publishes (default: <parent of
	// ResearchDir>/registry). ResearchRegistryStaleSeconds bounds how old its manifest may be.
	ResearchRegistryDir          string
	ResearchRegistryStaleSeconds int
	// ResearchRehabilitationDir is where the model rehabilitation engine publishes (default: <parent of ResearchDir>/rehabilitation).
	ResearchRehabilitationDir string
	// ResearchWeightingDir is where the dynamic model weighting engine publishes (default: <parent of ResearchDir>/weighting).
	ResearchWeightingDir string
	// ResearchRiskDir is where the risk and capital allocation engine publishes (default: <parent of ResearchDir>/risk-intelligence).
	ResearchRiskDir string
	// ResearchExecutionDir is where the entry and exit intelligence engine publishes (default: <parent of ResearchDir>/execution-intelligence).
	ResearchExecutionDir string
	// ResearchRegimeDir is where Market Regime Intelligence publishes (default: <parent of ResearchDir>/regime).
	ResearchRegimeDir string
	// ResearchFusionDir is where Central Decision Fusion publishes (default: <parent of ResearchDir>/fusion).
	ResearchFusionDir string
	// ResearchLeverageDir is where Autonomous Leverage Exploration publishes (default: <parent of ResearchDir>/leverage-intelligence).
	ResearchLeverageDir string
	// ResearchDecisionEvaluationDir is where the Decision Evaluation engine publishes (default: <parent of ResearchDir>/decision-evaluation).
	ResearchDecisionEvaluationDir string
	// ResearchReplayDir is where the Historical Replay engine publishes (default: <parent of ResearchDir>/replay).
	ResearchReplayDir string
	// ResearchPromotionDir is where the promotion controller publishes (default: <parent of ResearchDir>/promotion).
	ResearchPromotionDir string
	// ResearchEconomicsDir is where the economics engine publishes (default: <parent of ResearchDir>/economics).
	ResearchEconomicsDir string
	// ResearchCampaignDir is where the historical-campaign exporter publishes (default: <parent of ResearchDir>/campaign).
	ResearchCampaignDir string
	// ResearchReleaseDir is where the deployment tooling writes the installed-release receipt (default: <parent of ResearchDir>/release).
	ResearchReleaseDir string
}

// ValidateExposure prevents an accidental LAN/public trading endpoint. A
// non-loopback bind is intentional only when it is paired with API auth.
func (c *Config) ValidateExposure() error {
	addr := strings.TrimSpace(c.BindAddress)
	if addr == "" || strings.EqualFold(addr, "localhost") {
		return nil
	}
	ip := net.ParseIP(addr)
	if ip != nil && ip.IsLoopback() {
		return nil
	}
	if strings.TrimSpace(c.APIToken) == "" {
		return fmt.Errorf("PEZ_BIND_ADDR=%q requires PEZ_API_TOKEN", addr)
	}
	return nil
}

func Load() *Config {
	return &Config{
		Port:                 getEnv("PORT", "5000"),
		BindAddress:          strings.TrimSpace(getEnv("PEZ_BIND_ADDR", "127.0.0.1")),
		MainnetURL:           "https://api.hyperliquid.xyz",
		TestnetURL:           "https://testnet-api.hyperliquid.xyz",
		ServeWeb:             getEnvBool("PEZ_SERVE_WEB", true),
		AllowedOrigins:       getEnvCSV("PEZ_ALLOWED_ORIGINS"),
		WebAPIBaseURL:        strings.TrimSpace(getEnv("PEZ_WEB_API_BASE_URL", "")),
		BotStateFile:         strings.TrimSpace(getEnv("PEZ_BOT_STATE_FILE", "data/bot-state.json")),
		XNewsMirrorBase:      strings.TrimSpace(getEnv("PEZ_X_NEWS_MIRROR_BASE", "")),
		XNewsAccounts:        getEnvCSV("PEZ_X_NEWS_ACCOUNTS"),
		NewsExtraRSSFeeds:    getEnvCSV("PEZ_NEWS_EXTRA_RSS_FEEDS"),
		BskyNewsAccounts:     getEnvCSV("PEZ_BSKY_NEWS_ACCOUNTS"),
		APIToken:             strings.TrimSpace(getEnv("PEZ_API_TOKEN", "")),
		QuickNodeWsURL:       strings.TrimSpace(getEnv("HL_QUICKNODE_WS", "")),
		QuickNodeMinNotional: getEnvFloat("HL_QUICKNODE_MIN_NOTIONAL", 10000),

		ResearchEnabled:      getEnvBool("PEZ_RESEARCH_ENABLED", false),
		ResearchDir:          strings.TrimSpace(getEnv("PEZ_RESEARCH_DIR", "research/runtime/publish")),
		ResearchStaleSeconds: getEnvInt("PEZ_RESEARCH_STALE_SECONDS", 300),
		ResearchOllamaURL:    strings.TrimSpace(getEnv("PEZ_RESEARCH_OLLAMA_URL", "")),

		ResearchRegistryDir:           strings.TrimSpace(getEnv("PEZ_RESEARCH_REGISTRY_DIR", "")),
		ResearchRehabilitationDir:     strings.TrimSpace(getEnv("PEZ_RESEARCH_REHABILITATION_DIR", "")),
		ResearchWeightingDir:          strings.TrimSpace(getEnv("PEZ_RESEARCH_WEIGHTING_DIR", "")),
		ResearchRiskDir:               strings.TrimSpace(getEnv("PEZ_RESEARCH_RISK_DIR", "")),
		ResearchExecutionDir:          strings.TrimSpace(getEnv("PEZ_RESEARCH_EXECUTION_DIR", "")),
		ResearchRegimeDir:             strings.TrimSpace(getEnv("PEZ_RESEARCH_REGIME_DIR", "")),
		ResearchFusionDir:             strings.TrimSpace(getEnv("PEZ_RESEARCH_FUSION_DIR", "")),
		ResearchLeverageDir:           strings.TrimSpace(getEnv("PEZ_RESEARCH_LEVERAGE_DIR", "")),
		ResearchDecisionEvaluationDir: strings.TrimSpace(getEnv("PEZ_RESEARCH_DECISION_EVALUATION_DIR", "")),
		ResearchReplayDir:             strings.TrimSpace(getEnv("PEZ_RESEARCH_REPLAY_DIR", "")),
		ResearchPromotionDir:          strings.TrimSpace(getEnv("PEZ_RESEARCH_PROMOTION_DIR", "")),
		ResearchEconomicsDir:          strings.TrimSpace(getEnv("PEZ_RESEARCH_ECONOMICS_DIR", "")),
		ResearchCampaignDir:           strings.TrimSpace(getEnv("PEZ_RESEARCH_CAMPAIGN_DIR", "")),
		ResearchReleaseDir:            strings.TrimSpace(getEnv("PEZ_RESEARCH_RELEASE_DIR", "")),
		ResearchRegistryStaleSeconds:  getEnvInt("PEZ_RESEARCH_REGISTRY_STALE_SECONDS", 1200),
	}
}

func getEnvInt(key string, defaultValue int) int {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return defaultValue
	}
	if value, err := strconv.Atoi(raw); err == nil && value > 0 {
		return value
	}
	return defaultValue
}

func getEnvFloat(key string, defaultValue float64) float64 {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return defaultValue
	}
	if value, err := strconv.ParseFloat(raw, 64); err == nil {
		return value
	}
	return defaultValue
}

func getEnv(key, defaultValue string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return defaultValue
}

func getEnvBool(key string, defaultValue bool) bool {
	value := os.Getenv(key)
	switch value {
	case "1", "true", "TRUE", "yes", "YES", "on", "ON":
		return true
	case "0", "false", "FALSE", "no", "NO", "off", "OFF":
		return false
	default:
		return defaultValue
	}
}

func getEnvCSV(key string) []string {
	raw := strings.TrimSpace(os.Getenv(key))
	if raw == "" {
		return nil
	}
	parts := strings.Split(raw, ",")
	values := make([]string, 0, len(parts))
	for _, part := range parts {
		value := strings.TrimSpace(part)
		if value == "" {
			continue
		}
		values = append(values, value)
	}
	return values
}
