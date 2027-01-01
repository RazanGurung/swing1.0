package research

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"strings"
	"time"
)

// Publication manifests.
//
// Every engine writes manifest.json last, as the commit marker of one publication. Two manifest shapes exist in production:
//
//	envelope: {"schema_version":1,"generated_at":"...","data":{"files":{"summary.json":"<sha256>" | {"sha256":"..","bytes":n}} | ["summary.json"]}}
//	legacy:   {"schema_version":1,"snapshot_id":"..","generated_at":"..","expires_at":"..","mode":"..","files":["summary","health"],"light":true}
//
// The two are normalized into one manifestInfo here. This compatibility applies to manifests only: ordinary section files keep
// the strict {schema_version, generated_at, data} envelope.

const (
	manifestFormatEnvelope = "envelope"
	manifestFormatLegacy   = "legacy"
)

// Integrity describes how strongly a served section was tied to its manifest.
const (
	IntegrityDigest     = "digest_verified" // the manifest supplied a SHA-256 for this file and it matched
	IntegrityGeneration = "generation_only" // tied to the manifest by generation (and snapshot id where available); no digest exists
	IntegrityNoManifest = "no_manifest"     // no manifest was published; nothing to compare against
	integrityCarried    = "carried_forward" // a light publication left this file from an earlier full publication
)

type manifestInfo struct {
	Format               string
	SchemaVersion        int
	GeneratedAt          time.Time
	SnapshotID           string
	ExpiresAt            *time.Time
	Mode                 string
	Software             string
	Protocol             string
	ProductionActivation *bool
	Light                bool
	// Files is the file inventory keyed by a clean relative path with the .json extension. The value is the SHA-256 (lower-case hex) or "".
	Files map[string]string
	// Sizes holds the byte count where the manifest supplies one.
	Sizes map[string]int64
}

type manifestDoc struct {
	SchemaVersion        int             `json:"schema_version"`
	GeneratedAt          string          `json:"generated_at"`
	SnapshotID           string          `json:"snapshot_id"`
	ExpiresAt            string          `json:"expires_at"`
	Mode                 string          `json:"mode"`
	Software             string          `json:"software"`
	Protocol             string          `json:"protocol"`
	ProductionActivation *bool           `json:"production_activation"`
	Light                bool            `json:"light"`
	Files                json.RawMessage `json:"files"`
	Data                 json.RawMessage `json:"data"`
}

// cleanInventoryName returns the canonical inventory key, or false for anything that could leave the publication directory.
func cleanInventoryName(n string) (string, bool) {
	if n == "" || strings.ContainsAny(n, "\\\x00") || strings.HasPrefix(n, "/") {
		return "", false
	}
	for _, seg := range strings.Split(n, "/") {
		if seg == "" || seg == "." || seg == ".." {
			return "", false
		}
	}
	c := path.Clean(n)
	if c != n {
		return "", false
	}
	if path.Ext(c) == "" {
		c += ".json"
	}
	return c, true
}

func parseDigest(v string) (string, bool) {
	v = strings.TrimPrefix(strings.ToLower(strings.TrimSpace(v)), "sha256:")
	if len(v) != 64 {
		return "", false
	}
	if _, err := hex.DecodeString(v); err != nil {
		return "", false
	}
	return v, true
}

func parseInventory(raw json.RawMessage, info *manifestInfo) error {
	raw = bytes.TrimSpace(raw)
	if len(raw) == 0 || string(raw) == "null" {
		return nil
	}
	info.Files = map[string]string{}
	info.Sizes = map[string]int64{}
	switch raw[0] {
	case '[':
		var names []string
		if err := json.Unmarshal(raw, &names); err != nil {
			return errors.New("the manifest file inventory is not a list of names")
		}
		for _, n := range names {
			c, ok := cleanInventoryName(n)
			if !ok {
				return fmt.Errorf("the manifest file inventory contains an unsafe name %q", n)
			}
			info.Files[c] = ""
		}
	case '{':
		var m map[string]json.RawMessage
		if err := json.Unmarshal(raw, &m); err != nil {
			return errors.New("the manifest file inventory is not an object")
		}
		for n, v := range m {
			c, ok := cleanInventoryName(n)
			if !ok {
				return fmt.Errorf("the manifest file inventory contains an unsafe name %q", n)
			}
			var digest string
			var obj struct {
				SHA256 string `json:"sha256"`
				Bytes  *int64 `json:"bytes"`
			}
			if json.Unmarshal(v, &digest) == nil {
				// plain digest string
			} else if json.Unmarshal(v, &obj) == nil && (obj.SHA256 != "" || obj.Bytes != nil) {
				digest = obj.SHA256
				if obj.Bytes != nil {
					if *obj.Bytes < 0 {
						return fmt.Errorf("the manifest lists a negative size for %q", n)
					}
					info.Sizes[c] = *obj.Bytes
				}
			} else {
				return fmt.Errorf("the manifest lists an unreadable entry for %q", n)
			}
			if digest != "" {
				d, ok := parseDigest(digest)
				if !ok {
					return fmt.Errorf("the manifest lists a malformed SHA-256 for %q", n)
				}
				info.Files[c] = d
			} else {
				info.Files[c] = ""
			}
		}
	default:
		return errors.New("the manifest file inventory has an unsupported shape")
	}
	return nil
}

// parseManifest validates and normalizes either supported manifest shape. Any structural problem is an error: an unreadable manifest is
// never treated as an absent one.
func parseManifest(raw []byte) (*manifestInfo, error) {
	var d manifestDoc
	if err := json.Unmarshal(raw, &d); err != nil {
		return nil, errors.New("The publication manifest is not valid JSON.")
	}
	if d.SchemaVersion < 1 || d.SchemaVersion > SchemaVersion {
		return nil, fmt.Errorf("Unsupported manifest schema_version %d (this server understands up to %d).", d.SchemaVersion, SchemaVersion)
	}
	ts, err := time.Parse(time.RFC3339, d.GeneratedAt)
	if err != nil {
		return nil, errors.New("The publication manifest has a missing or invalid generated_at timestamp (RFC 3339 UTC required).")
	}
	info := &manifestInfo{SchemaVersion: d.SchemaVersion, GeneratedAt: ts.UTC(), SnapshotID: d.SnapshotID, Mode: d.Mode, Software: d.Software, Protocol: d.Protocol, ProductionActivation: d.ProductionActivation, Light: d.Light}
	if d.ExpiresAt != "" {
		e, err := time.Parse(time.RFC3339, d.ExpiresAt)
		if err != nil {
			return nil, errors.New("The publication manifest has an invalid expires_at timestamp.")
		}
		e = e.UTC()
		info.ExpiresAt = &e
	}
	data := bytes.TrimSpace(d.Data)
	if len(data) > 0 && string(data) != "null" {
		info.Format = manifestFormatEnvelope
		var env struct {
			Files json.RawMessage `json:"files"`
		}
		if data[0] != '{' || json.Unmarshal(data, &env) != nil {
			return nil, errors.New("The publication manifest data is not an object.")
		}
		if err := parseInventory(env.Files, info); err != nil {
			return nil, errors.New("The publication manifest is invalid: " + err.Error() + ".")
		}
		return info, nil
	}
	info.Format = manifestFormatLegacy
	if err := parseInventory(d.Files, info); err != nil {
		return nil, errors.New("The publication manifest is invalid: " + err.Error() + ".")
	}
	return info, nil
}

// loadManifest reads dir/manifest.json through the same regular-file, size and cache protections as any snapshot. The returned snapshot
// carries only the manifest's generation so that freshness code written for envelope manifests keeps working.
func (s *Service) loadManifest(dir string) loadResult {
	const name = manifestFile
	if dir == "" {
		return loadResult{state: StateUnavailable, message: "The research directory is not configured."}
	}
	cacheKey := dir + "|" + name
	li, err := os.Lstat(filepath.Join(dir, name))
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return loadResult{state: StateUnavailable, message: "The research service has not published this data yet."}
		}
		return loadResult{state: StateInvalid, message: "The publication manifest cannot be read."}
	}
	s.mu.Lock()
	if c, ok := s.cache[cacheKey]; ok && c.size == li.Size() && c.modTime.Equal(li.ModTime()) {
		snap := c.snap
		s.mu.Unlock()
		return loadResult{state: StateOK, snap: snap}
	}
	s.mu.Unlock()

	f, fi, err := s.openRegularIn(dir, name)
	if err != nil {
		return loadResult{state: StateInvalid, message: "The publication manifest is not a readable regular file."}
	}
	defer f.Close()
	if fi.Size() > maxSnapshotBytes {
		return loadResult{state: StateInvalid, message: "The publication manifest exceeds the size limit and was ignored."}
	}
	raw, err := io.ReadAll(io.LimitReader(f, maxSnapshotBytes+1))
	if err != nil || int64(len(raw)) > maxSnapshotBytes {
		return loadResult{state: StateInvalid, message: "The publication manifest could not be read within limits."}
	}
	info, perr := parseManifest(raw)
	if perr != nil {
		return loadResult{state: StateInvalid, message: perr.Error()}
	}
	sum := sha256.Sum256(raw)
	snap := &snapshot{SchemaVersion: info.SchemaVersion, GeneratedAt: info.GeneratedAt, SnapshotID: info.SnapshotID, Digest: hex.EncodeToString(sum[:]), Data: map[string]any{}, Manifest: info}

	s.mu.Lock()
	if len(s.cache) >= maxCachedSnapshots {
		s.cache = make(map[string]*cachedSnapshot)
	}
	s.cache[cacheKey] = &cachedSnapshot{modTime: fi.ModTime(), size: fi.Size(), snap: snap}
	s.mu.Unlock()
	return loadResult{state: StateOK, snap: snap}
}
