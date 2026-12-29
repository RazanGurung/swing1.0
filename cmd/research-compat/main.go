// Command research-compat is a read-only release compatibility checker. It runs the Research Lab's real snapshot readers against a publication
// directory (for example ~/jev-lab/research/runtime/publish on Ubuntu) and reports, as JSON and as a short summary, what the dashboard would see.
//
// It never starts the trading server, opens an exchange connection or a database, or writes anywhere except the optional -json file.
//
//	research-compat -dir /home/rajan/jev-lab/research/runtime/publish [-json report.json] [-inventory deploy/releases/route-inventory-v2.json] [-stale-after 12h]
//
// Exit status: 0 when every available section reads cleanly, 1 when any section is invalid or from mixed generations, a manifest is unreadable, or a required
// section is unavailable. Stale data and optional unavailable sections are reported but are not failures.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"log/slog"
	"os"
	"sort"
	"sync/atomic"
	"time"

	"hyperliquid-go/internal/research"
)

// countingHandler counts warnings and errors logged by the readers (for example an unparseable manifest) and prints nothing.
type countingHandler struct{ n *atomic.Int64 }

func (countingHandler) Enabled(context.Context, slog.Level) bool { return true }
func (h countingHandler) Handle(_ context.Context, r slog.Record) error {
	if r.Level >= slog.LevelWarn {
		h.n.Add(1)
	}
	return nil
}
func (h countingHandler) WithAttrs([]slog.Attr) slog.Handler { return h }
func (h countingHandler) WithGroup(string) slog.Handler      { return h }

func main() {
	dir := flag.String("dir", "", "publication directory (PEZ_RESEARCH_DIR); sibling engine directories are resolved beside it")
	out := flag.String("json", "", "write the machine-readable report to this file")
	inv := flag.String("inventory", "", "route inventory to cross-check against the probed sections")
	stale := flag.Duration("stale-after", 12*time.Hour, "age after which a publication is reported stale")
	flag.Parse()
	if *dir == "" || !research.DirsExist(*dir) {
		fmt.Fprintln(os.Stderr, "research-compat: -dir must name an existing publication directory")
		os.Exit(2)
	}
	var warnings atomic.Int64
	slog.SetDefault(slog.New(countingHandler{n: &warnings}))
	svc := research.NewService(research.Config{Enabled: true, Dir: *dir, StaleAfter: *stale})
	rep := svc.Compat()

	type result struct {
		research.CompatReport
		WarningsLogged  int64    `json:"warnings_logged_while_reading"`
		InventoryRoutes int      `json:"inventory_routes,omitempty"`
		InventoryGaps   []string `json:"inventory_features_without_probed_sections,omitempty"`
		Acceptance      []string `json:"acceptance_failures"`
	}
	res := result{CompatReport: rep, WarningsLogged: warnings.Load(), Acceptance: []string{}}
	if *inv != "" {
		if b, err := os.ReadFile(*inv); err == nil {
			var doc struct {
				Total  int `json:"total_research_routes"`
				Routes []struct {
					Feature string `json:"feature"`
					Source  string `json:"source_snapshot"`
				} `json:"routes"`
			}
			if json.Unmarshal(b, &doc) == nil {
				res.InventoryRoutes = doc.Total
				probed := map[string]bool{}
				for _, s := range rep.Sections {
					probed[s.Feature] = true
				}
				gaps := map[string]bool{}
				for _, r := range doc.Routes {
					if r.Source != "" && !probed[r.Feature] {
						gaps[r.Feature] = true
					}
				}
				for g := range gaps {
					res.InventoryGaps = append(res.InventoryGaps, g)
				}
				sort.Strings(res.InventoryGaps)
			}
		}
	}
	sm := rep.Summary
	if sm.Invalid > 0 {
		res.Acceptance = append(res.Acceptance, fmt.Sprintf("%d section(s) invalid", sm.Invalid))
	}
	if sm.Degraded > 0 {
		res.Acceptance = append(res.Acceptance, fmt.Sprintf("%d section(s) from mixed generations", sm.Degraded))
	}
	if sm.ManifestsInvalid > 0 {
		res.Acceptance = append(res.Acceptance, fmt.Sprintf("%d manifest(s) unreadable", sm.ManifestsInvalid))
	}
	if res.WarningsLogged > 0 {
		res.Acceptance = append(res.Acceptance, fmt.Sprintf("%d reader warning(s) logged", res.WarningsLogged))
	}
	if sm.UnavailableRequired > 0 {
		res.Acceptance = append(res.Acceptance, fmt.Sprintf("%d required section(s) unavailable", sm.UnavailableRequired))
	}
	if len(res.InventoryGaps) > 0 {
		res.Acceptance = append(res.Acceptance, fmt.Sprintf("inventory features with no probed section: %v", res.InventoryGaps))
	}
	if *out != "" {
		b, _ := json.MarshalIndent(res, "", "  ")
		if err := os.WriteFile(*out, append(b, '\n'), 0o644); err != nil {
			fmt.Fprintln(os.Stderr, "research-compat:", err)
			os.Exit(2)
		}
	}
	fmt.Printf("sections checked      %d\n", sm.Checked)
	fmt.Printf("available             %d (stale %d)\n", sm.Available, sm.Stale)
	fmt.Printf("integrity             digest-verified %d, generation-only %d, carried-forward %d, no manifest %d\n", sm.DigestVerified, sm.GenerationOnly, sm.CarriedForward, sm.NoManifest)
	fmt.Printf("unavailable           required %d, optional %d\n", sm.UnavailableRequired, sm.UnavailableOptional)
	fmt.Printf("invalid / mixed-gen   %d / %d\n", sm.Invalid, sm.Degraded)
	fmt.Printf("manifests             %d (invalid %d, absent %d)\n", len(rep.Manifests), sm.ManifestsInvalid, sm.ManifestsAbsent)
	fmt.Printf("reader warnings       %d\n", res.WarningsLogged)
	for _, s := range rep.Sections {
		if s.State != "ok" {
			fmt.Printf("  %-12s %-24s %-12s optional=%v %s\n", s.State, s.Feature, s.Section, s.Optional, s.Message)
		}
	}
	if len(res.Acceptance) == 0 {
		fmt.Println("RESULT: PASS")
		return
	}
	fmt.Println("RESULT: FAIL")
	for _, a := range res.Acceptance {
		fmt.Println("  -", a)
	}
	os.Exit(1)
}
