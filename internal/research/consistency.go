package research

import (
	"fmt"
	"time"
)

// Snapshot consistency.
//
// An engine publishes many files and writes manifest.json last, as the commit marker. Every file of one publication carries the same generated_at.
// A reader that opens a section while a publication is in progress can therefore see a section from one generation next to a manifest from
// another. Serving that would mix generations in one view, so the section is re-read a bounded number of times and, if the two still disagree,
// withheld with a degraded state. The last good snapshot is never discarded by the publisher, so the next successful read recovers by itself.
//
// An engine whose manifest is absent (an older publisher) is served as before: there is nothing to compare against, and nothing is invented.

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

// loadConsistent reads dir/name and verifies it belongs to the same publication as dir/manifest.json.
func (s *Service) loadConsistent(dir, name string, collection bool) loadResult {
	var res loadResult
	for attempt := 0; attempt < consistencyAttempts; attempt++ {
		res = s.loadIn(dir, name, collection, nil)
		if res.state != StateOK || res.snap == nil || name == manifestFile {
			return res
		}
		m := s.loadIn(dir, manifestFile, false, nil)
		if m.state != StateOK || m.snap == nil {
			return res // no manifest to compare with: an older publisher, or one that has not finished its first publication
		}
		if sameGeneration(res.snap.GeneratedAt, m.snap.GeneratedAt) {
			return res
		}
		if attempt+1 < consistencyAttempts {
			time.Sleep(consistencyRetryDelay)
		}
	}
	m := s.loadIn(dir, manifestFile, false, nil)
	msg := "The published report is being replaced and no internally consistent snapshot could be read yet. Nothing is shown rather than a mix of two generations."
	if res.snap != nil && m.snap != nil {
		msg = fmt.Sprintf("%s (section generated %s, manifest %s)", msg, res.snap.GeneratedAt.UTC().Format(time.RFC3339), m.snap.GeneratedAt.UTC().Format(time.RFC3339))
	}
	return loadResult{state: StateDegraded, message: msg}
}
