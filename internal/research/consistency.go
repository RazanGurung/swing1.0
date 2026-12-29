package research

import (
	"fmt"
	"strings"
	"time"
)

// Snapshot consistency.
//
// An engine publishes many files and writes manifest.json last, as the commit marker. Every file of one publication carries the same generated_at.
// A reader that opens a section while a publication is in progress can therefore see a section from one generation next to a manifest from
// another. Serving that would mix generations in one view, so the section is re-read a bounded number of times and, if the two still disagree,
// withheld with a degraded state. The last good snapshot is never discarded by the publisher, so the next successful read recovers by itself.
//
// Both production manifest shapes are understood (see manifest.go). What a section is checked against:
//
//   - the manifest's generated_at (always) and, for legacy manifests, snapshot_id (when both sides carry one);
//   - the manifest's file inventory, when it lists any files: a file outside the inventory is refused, except in a "light" publication,
//     which only rewrites some files and deliberately leaves the others from an earlier full publication (those are served as carried forward,
//     with their own generated_at, and are never compared with the light manifest's generation). Per-record files in sub-directories that the
//     inventory does not list are treated the same way;
//   - the manifest's SHA-256 for that file, when it supplies one.
//
// A manifest that is absent (an older publisher) means nothing is compared and nothing is invented. A manifest that exists but cannot be
// read is a different condition: it is reported as invalid and the section is withheld. It is never treated as absent.

// StateDegraded means the section and its manifest belong to different publications and no consistent view could be obtained.
const StateDegraded State = "degraded"

var (
	consistencyAttempts   = 3
	consistencyRetryDelay = 40 * time.Millisecond
)

const manifestFile = "manifest.json"

func sameGeneration(a, b time.Time) bool {
	return a.UTC().Truncate(time.Second).Equal(b.UTC().Truncate(time.Second))
}

type consistencyFault int

const (
	faultNone consistencyFault = iota
	faultGeneration
	faultSnapshotID
	faultDigest
	faultInventory
)

// checkAgainstManifest compares one section result with the manifest it was published under.
func (s *Service) checkAgainstManifest(name string, res *loadResult, mi *manifestInfo) consistencyFault {
	res.expired = mi.ExpiresAt != nil && !s.now().Before(*mi.ExpiresAt)
	digest, listed := "", true
	if len(mi.Files) > 0 {
		digest, listed = mi.Files[name]
	}
	if !listed {
		// A light publication rewrites only some files, and per-record detail files in sub-directories are written once and kept; neither is
		// part of this manifest's generation, so each keeps its own. Any other unlisted file is not part of the publication.
		if mi.Light || strings.Contains(name, "/") {
			res.integrity = integrityCarried
			return faultNone
		}
		return faultInventory
	}
	if !sameGeneration(res.snap.GeneratedAt, mi.GeneratedAt) {
		return faultGeneration
	}
	// Legacy manifests name the publication with a top-level snapshot_id that every file of it repeats. Envelope-manifest engines (execution, regime, risk) give each
	// file its own content id, so a different id there is normal and the digest and generation checks carry the integrity instead.
	if mi.Format == manifestFormatLegacy && mi.SnapshotID != "" && res.snap.SnapshotID != "" && mi.SnapshotID != res.snap.SnapshotID {
		return faultSnapshotID
	}
	if digest != "" {
		if digest != res.snap.Digest {
			return faultDigest
		}
		res.integrity = IntegrityDigest
		return faultNone
	}
	res.integrity = IntegrityGeneration
	return faultNone
}

// loadConsistent reads dir/name and verifies it belongs to the same publication as dir/manifest.json.
func (s *Service) loadConsistent(dir, name string, collection bool) loadResult {
	var res loadResult
	var fault consistencyFault
	manifestProblem := ""
	for attempt := 0; attempt < consistencyAttempts; attempt++ {
		res = s.loadIn(dir, name, collection, nil)
		if res.state != StateOK || res.snap == nil || name == manifestFile {
			return res
		}
		m := s.loadIn(dir, manifestFile, false, nil)
		switch {
		case m.state == StateUnavailable && m.snap == nil:
			res.integrity = IntegrityNoManifest
			return res // an older publisher, or one that has not finished its first publication
		case m.state != StateOK || m.snap == nil || m.snap.Manifest == nil:
			// A manifest being rewritten in place can be read half-written, so an unreadable manifest is retried a bounded number of times before it is reported.
			manifestProblem = m.message
			if manifestProblem == "" {
				manifestProblem = "The publication manifest could not be read."
			}
			if attempt+1 < consistencyAttempts {
				time.Sleep(consistencyRetryDelay)
			}
			continue
		}
		manifestProblem = ""
		fault = s.checkAgainstManifest(name, &res, m.snap.Manifest)
		if fault == faultNone {
			return res
		}
		if attempt+1 < consistencyAttempts {
			time.Sleep(consistencyRetryDelay)
		}
	}
	if manifestProblem != "" {
		return loadResult{state: StateInvalid, message: manifestProblem + " Nothing is shown rather than data that cannot be tied to its publication."}
	}
	m := s.loadIn(dir, manifestFile, false, nil)
	switch fault {
	case faultInventory:
		return loadResult{state: StateInvalid, message: "This file is not part of the publication its manifest describes, so it was not served."}
	case faultDigest:
		return loadResult{state: StateInvalid, message: "The published file does not match the SHA-256 recorded in its manifest. Nothing is shown rather than data that may be corrupt or from another publication."}
	}
	msg := "The published report is being replaced and no internally consistent snapshot could be read yet. Nothing is shown rather than a mix of two generations."
	if fault == faultSnapshotID {
		msg = "The section and its manifest carry different snapshot ids, so they are not from one publication. Nothing is shown rather than a mix of two generations."
	}
	if res.snap != nil && m.snap != nil {
		msg = fmt.Sprintf("%s (section generated %s, manifest %s)", msg, res.snap.GeneratedAt.UTC().Format(time.RFC3339), m.snap.GeneratedAt.UTC().Format(time.RFC3339))
	}
	return loadResult{state: StateDegraded, message: msg}
}

// publicationFreshness reports how old a publication is, using the manifest's generation when there is one and otherwise the section's.
// A manifest that has passed its own expires_at marks the publication stale even before the configured window elapses.
func (s *Service) publicationFreshness(dir string, fallback loadResult, stale time.Duration) Freshness {
	m := s.loadIn(dir, manifestFile, false, nil)
	t := fallback.snap
	if m.snap != nil && fallback.integrity != integrityCarried {
		t = m.snap // a carried-forward file reports its own generation, not the manifest's
	}
	if t == nil {
		return Freshness{StaleAfterSeconds: int(stale / time.Second), Stale: true}
	}
	g := t.GeneratedAt
	age := s.now().Sub(g).Seconds()
	if age < 0 {
		age = 0
	}
	f := Freshness{GeneratedAt: &g, AgeSeconds: &age, Stale: time.Duration(age*float64(time.Second)) > stale, StaleAfterSeconds: int(stale / time.Second), Integrity: fallback.integrity}
	if fallback.expired {
		f.Expired, f.Stale = true, true
	}
	return f
}
