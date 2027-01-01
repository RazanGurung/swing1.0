package preferences

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

func TestFrontendPaletteMatchesTemplateSchema(t *testing.T) {
	source, err := os.ReadFile(filepath.Join("..", "..", "web", "src", "services", "color-palette.js"))
	if err != nil {
		t.Fatal(err)
	}
	keysBlock := regexp.MustCompile(`(?s)export const COLOR_KEYS = Object\.freeze\(\[(.*?)\]\);`).FindSubmatch(source)
	defaultsBlock := regexp.MustCompile(`(?s)export const DEFAULT_COLOR_PALETTE = Object\.freeze\(\{(.*?)\}\);`).FindSubmatch(source)
	if len(keysBlock) != 2 || len(defaultsBlock) != 2 {
		t.Fatal("could not read frontend palette declarations")
	}
	keyRE := regexp.MustCompile(`'([A-Za-z]+)'`)
	frontendKeys := make(map[string]bool)
	for _, match := range keyRE.FindAllSubmatch(keysBlock[1], -1) {
		frontendKeys[string(match[1])] = true
	}
	if len(frontendKeys) != len(ColorKeys) {
		t.Fatalf("frontend has %d colors, template schema has %d", len(frontendKeys), len(ColorKeys))
	}
	defaultRE := regexp.MustCompile(`(?m)^\s*([A-Za-z]+): '(#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?)'`)
	frontendDefaults := make(map[string]string)
	for _, match := range defaultRE.FindAllSubmatch(defaultsBlock[1], -1) {
		frontendDefaults[string(match[1])] = strings.ToLower(string(match[2]))
	}
	for _, key := range ColorKeys {
		if !frontendKeys[key] {
			t.Errorf("template key %q is absent from frontend", key)
		}
		if frontendDefaults[key] != DefaultColorPalette[key] {
			t.Errorf("default for %q differs: frontend %q, template %q", key, frontendDefaults[key], DefaultColorPalette[key])
		}
	}
}

func TestEmptyColorTemplates(t *testing.T) {
	doc := EmptyColorTemplates()
	if doc.Version != ColorTemplatesVersion {
		t.Fatalf("version = %d, want %d", doc.Version, ColorTemplatesVersion)
	}
	if len(doc.Slots) != ColorTemplateSlotCount {
		t.Fatalf("slots = %d, want %d", len(doc.Slots), ColorTemplateSlotCount)
	}
	for i, slot := range doc.Slots {
		if slot.Index != i {
			t.Fatalf("slot[%d].Index = %d", i, slot.Index)
		}
		if slot.Colors != nil {
			t.Fatalf("slot[%d] expected empty colors", i)
		}
	}
}

func TestNormalizeHexColor(t *testing.T) {
	got, ok := NormalizeHexColor("A1b2C3")
	if !ok || got != "#a1b2c3" {
		t.Fatalf("got %q ok=%v", got, ok)
	}
	if _, ok := NormalizeHexColor("#12345"); ok {
		t.Fatal("expected reject short hex")
	}
	if got, ok := NormalizeHexColor("#12345678"); !ok || got != "#12345678" {
		t.Fatalf("got %q ok=%v, want transparent hex", got, ok)
	}
	if _, ok := NormalizeHexColor("#123456789"); ok {
		t.Fatal("expected reject invalid long hex")
	}
}

func TestLoadMissingFileIsEmpty(t *testing.T) {
	doc, err := LoadColorTemplates(filepath.Join(t.TempDir(), "missing.json"))
	if err != nil {
		t.Fatalf("LoadColorTemplates: %v", err)
	}
	if len(doc.Slots) != ColorTemplateSlotCount {
		t.Fatalf("slots = %d", len(doc.Slots))
	}
	for _, slot := range doc.Slots {
		if slot.Colors != nil {
			t.Fatalf("expected empty slot %d", slot.Index)
		}
	}
}

func TestSaveLoadRoundTrip(t *testing.T) {
	path := filepath.Join(t.TempDir(), "color-palette-templates.json")
	palette := NormalizePalette(map[string]string{
		"bullish":         "#123abc80",
		"bearish":         "#ff0000",
		"nyBreakoutAbove": "#abc123",
		"nyBreakoutBelow": "#234cde",
	})
	doc := EmptyColorTemplates()
	doc.Slots[1].Colors = palette

	if err := SaveColorTemplates(path, doc); err != nil {
		t.Fatalf("Save: %v", err)
	}

	// No leftover temp files.
	matches, err := filepath.Glob(filepath.Join(filepath.Dir(path), ".*tmp-*"))
	if err != nil {
		t.Fatalf("glob: %v", err)
	}
	if len(matches) != 0 {
		t.Fatalf("leftover temps: %v", matches)
	}

	loaded, err := LoadColorTemplates(path)
	if err != nil {
		t.Fatalf("Load: %v", err)
	}
	if loaded.Slots[1].Colors == nil {
		t.Fatal("slot 1 empty after load")
	}
	if loaded.Slots[1].Colors["bullish"] != "#123abc80" {
		t.Fatalf("bullish = %q", loaded.Slots[1].Colors["bullish"])
	}
	if loaded.Slots[1].Colors["nyBreakoutAbove"] != "#abc12326" || loaded.Slots[1].Colors["nyBreakoutBelow"] != "#234cde26" {
		t.Fatalf("NY breakout colors not preserved: %v", loaded.Slots[1].Colors)
	}
	// Defaults filled for unspecified keys.
	if loaded.Slots[1].Colors["drawing"] != DefaultColorPalette["drawing"] {
		t.Fatalf("drawing default missing: %q", loaded.Slots[1].Colors["drawing"])
	}
	if loaded.Slots[0].Colors != nil || loaded.Slots[2].Colors != nil {
		t.Fatal("other slots should stay empty")
	}

	info, err := os.Stat(path)
	if err != nil {
		t.Fatalf("stat: %v", err)
	}
	if info.Mode().Perm() != 0o600 {
		t.Fatalf("mode = %#o, want 0600", info.Mode().Perm())
	}
}

func TestNormalizeRejectsTooManySlots(t *testing.T) {
	doc := EmptyColorTemplates()
	doc.Slots = append(doc.Slots, ColorSlot{Index: 4})
	if _, err := NormalizeColorTemplates(doc); err == nil {
		t.Fatal("expected error for extra slots")
	}
}

func TestNormalizeRejectsAllInvalidColors(t *testing.T) {
	doc := EmptyColorTemplates()
	doc.Slots[0].Colors = map[string]string{"bullish": "nope"}
	if _, err := NormalizeColorTemplates(doc); err == nil {
		t.Fatal("expected error for invalid colors")
	}
}

func TestNormalizePartialPaletteFillsDefaults(t *testing.T) {
	doc := EmptyColorTemplates()
	doc.Slots[0].Colors = map[string]string{"bullish": "#ABCDEF", "bearish": "bad"}
	out, err := NormalizeColorTemplates(doc)
	if err != nil {
		t.Fatalf("Normalize: %v", err)
	}
	if out.Slots[0].Colors["bullish"] != "#abcdef" {
		t.Fatalf("bullish = %q", out.Slots[0].Colors["bullish"])
	}
	if out.Slots[0].Colors["bearish"] != DefaultColorPalette["bearish"] {
		t.Fatalf("invalid bearish should fall back, got %q", out.Slots[0].Colors["bearish"])
	}
}

func TestCorruptFileErrors(t *testing.T) {
	path := filepath.Join(t.TempDir(), "bad.json")
	if err := os.WriteFile(path, []byte("{not json"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := LoadColorTemplates(path); err == nil {
		t.Fatal("expected parse error")
	}
}

func TestJSONNullColors(t *testing.T) {
	raw := `{"version":1,"slots":[{"index":0,"colors":null},{"index":1,"colors":{"bullish":"#112233"}},{"index":2,"colors":null},{"index":3,"colors":null}]}`
	var doc ColorTemplatesDoc
	if err := json.Unmarshal([]byte(raw), &doc); err != nil {
		t.Fatal(err)
	}
	out, err := NormalizeColorTemplates(doc)
	if err != nil {
		t.Fatal(err)
	}
	if out.Slots[0].Colors != nil {
		t.Fatal("slot 0 should be empty")
	}
	if out.Slots[1].Colors["bullish"] != "#112233" {
		t.Fatalf("got %q", out.Slots[1].Colors["bullish"])
	}
}

func TestColorTemplatesRejectLostUpdateAndPreserveRevision(t *testing.T) {
	path := filepath.Join(t.TempDir(), "templates.json")
	original := EmptyColorTemplates()
	original.Slots[0].Colors = map[string]string{"bullish": "#112233"}
	first, err := CompareAndSaveColorTemplates(path, original)
	if err != nil || first.Revision != 1 {
		t.Fatalf("first save: %+v %v", first, err)
	}
	stale := EmptyColorTemplates()
	stale.Slots[1].Colors = map[string]string{"bullish": "#445566"}
	if _, err := CompareAndSaveColorTemplates(path, stale); err != ErrColorTemplatesConflict {
		t.Fatalf("lost update accepted: %v", err)
	}
	loaded, err := LoadColorTemplates(path)
	if err != nil || loaded.Revision != 1 || loaded.Slots[0].Colors["bullish"] != "#112233" || loaded.Slots[1].Colors != nil {
		t.Fatalf("stale save altered disk: %+v %v", loaded, err)
	}
	loaded.Slots[1].Colors = stale.Slots[1].Colors
	second, err := CompareAndSaveColorTemplates(path, loaded)
	if err != nil || second.Revision != 2 || second.Slots[0].Colors["bullish"] != "#112233" {
		t.Fatalf("rebased save: %+v %v", second, err)
	}
}
