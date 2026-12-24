package research

import (
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"
)

const (
	ollamaProbeTTL     = 15 * time.Second
	ollamaProbeTimeout = 1500 * time.Millisecond
	ollamaMaxBody      = 256 << 10
)

// OllamaStatus is a server-side reachability probe of the local Ollama
// service. The browser never contacts Ollama; this is the only code path that
// does, and only for the loopback URL named in PEZ_RESEARCH_OLLAMA_URL.
type OllamaStatus struct {
	Configured   bool          `json:"configured"`
	Reachable    *bool         `json:"reachable"` // nil when not configured / not probed
	Error        string        `json:"error,omitempty"`
	CheckedAt    *time.Time    `json:"checked_at,omitempty"`
	LoadedModels []OllamaModel `json:"loaded_models"`
}

// OllamaModel is a model currently resident in Ollama (from /api/ps).
type OllamaModel struct {
	Name          string `json:"name"`
	SizeBytes     int64  `json:"size_bytes"`
	SizeVRAMBytes int64  `json:"size_vram_bytes"`
	ExpiresAt     string `json:"expires_at,omitempty"`
}

type ollamaProbe struct {
	base   *url.URL
	err    string
	client *http.Client

	mu   sync.Mutex // also coalesces concurrent probes into one request
	last OllamaStatus
	at   time.Time
}

func newOllamaProbe(raw string) *ollamaProbe {
	p := &ollamaProbe{
		client: &http.Client{
			Timeout: ollamaProbeTimeout,
			CheckRedirect: func(*http.Request, []*http.Request) error {
				return http.ErrUseLastResponse
			},
		},
	}
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return p
	}
	u, err := url.Parse(raw)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" || u.User != nil {
		p.err = "misconfigured"
		return p
	}
	// Loopback only: this probe must never become a server-side request
	// forwarder to arbitrary hosts.
	host := u.Hostname()
	if ip := net.ParseIP(host); host != "localhost" && (ip == nil || !ip.IsLoopback()) {
		p.err = "misconfigured"
		return p
	}
	u.Path, u.RawQuery, u.Fragment = "", "", ""
	p.base = u
	return p
}

// OllamaStatus returns a cached probe result (at most one request per TTL).
func (s *Service) OllamaStatus() OllamaStatus {
	p := s.ollama
	if p == nil || (p.base == nil && p.err == "") {
		return OllamaStatus{LoadedModels: []OllamaModel{}}
	}
	if p.base == nil {
		return OllamaStatus{Configured: true, Error: p.err, LoadedModels: []OllamaModel{}}
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	if !p.at.IsZero() && s.now().Sub(p.at) < ollamaProbeTTL {
		return p.last
	}
	p.last = p.probe(s.now())
	p.at = s.now()
	return p.last
}

func (p *ollamaProbe) probe(now time.Time) OllamaStatus {
	checked := now.UTC()
	st := OllamaStatus{Configured: true, CheckedAt: &checked, LoadedModels: []OllamaModel{}}
	fail := func(code string) OllamaStatus {
		f := false
		st.Reachable = &f
		st.Error = code
		return st
	}
	ctx, cancel := context.WithTimeout(context.Background(), ollamaProbeTimeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, p.base.String()+"/api/ps", nil)
	if err != nil {
		return fail("misconfigured")
	}
	resp, err := p.client.Do(req)
	if err != nil {
		return fail("unreachable")
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fail("bad_response")
	}
	var body struct {
		Models []struct {
			Name      string `json:"name"`
			Size      int64  `json:"size"`
			SizeVRAM  int64  `json:"size_vram"`
			ExpiresAt string `json:"expires_at"`
		} `json:"models"`
	}
	if json.NewDecoder(io.LimitReader(resp.Body, ollamaMaxBody)).Decode(&body) != nil {
		return fail("bad_response")
	}
	t := true
	st.Reachable = &t
	for _, m := range body.Models {
		st.LoadedModels = append(st.LoadedModels, OllamaModel{
			Name: m.Name, SizeBytes: m.Size, SizeVRAMBytes: m.SizeVRAM, ExpiresAt: m.ExpiresAt,
		})
	}
	return st
}
