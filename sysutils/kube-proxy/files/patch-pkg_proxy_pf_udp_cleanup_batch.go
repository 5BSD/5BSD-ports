--- pkg/proxy/pf/udp_cleanup_batch.go.orig
+++ pkg/proxy/pf/udp_cleanup_batch.go
@@ -0,0 +1,163 @@
+package pf
+
+import (
+	"errors"
+	"fmt"
+)
+
+const udpCleanupBatchLimit = 64
+
+type udpCleanupRequest struct{ Anchor, Retired string }
+type udpCleanupResult struct {
+	Attempt      udpCleanupAttempt
+	Deleted      uint64
+	CompleteScan bool
+}
+
+// Structural errors reject the entire invocation before readback/backoff changes.
+// Per-work unavailability returns a joined diagnostic AND any successfully saved
+// attempts. A failed intent save ALWAYS returns zero attempts. Caller serializes
+// the whole begin/inventory/native/finish cycle and iterates returned attempts.
+func (j *udpJournal) beginUDPCleanupBatch(requests []udpCleanupRequest, read func(string) (string, error)) ([]udpCleanupAttempt, error) {
+	if j.blocked || j.data.Version != 2 {
+		return nil, fmt.Errorf("cleanup journal unavailable")
+	}
+	if len(requests) > udpCleanupBatchLimit || read == nil {
+		return nil, fmt.Errorf("invalid cleanup batch bound/readback")
+	}
+	seen := map[udpCleanupRequest]bool{}
+	for _, key := range requests {
+		if key.Anchor == "" || key.Retired == "" || seen[key] {
+			return nil, fmt.Errorf("invalid or duplicate cleanup request")
+		}
+		seen[key] = true
+	}
+	type observation struct {
+		fingerprint string
+		err         error
+	}
+	observed := map[string]observation{}
+	works := make([]udpCleanupWork, 0, len(requests))
+	attempts := make([]udpCleanupAttempt, 0, len(requests))
+	var failures []error
+	skip := func(key udpCleanupRequest, err error) {
+		failures = append(failures, fmt.Errorf("cleanup %s/%s: %w", key.Anchor, key.Retired, err))
+	}
+	for _, key := range requests {
+		r := j.data.Anchors[key.Anchor]
+		if r == nil || r.Active < 0 || r.Active >= len(r.History) || r.Pending != -1 {
+			skip(key, fmt.Errorf("no stable active view"))
+			continue
+		}
+		w, ok := r.Cleanup[key.Retired]
+		if !ok || w.Against != r.History[r.Active].Token {
+			skip(key, fmt.Errorf("cleanup view unavailable"))
+			continue
+		}
+		current, ok := r.Installed[w.Against]
+		old, oldOK := r.Installed[key.Retired]
+		if !ok || !oldOK || old.Kind != "cluster-ip" || current.Fingerprint != r.Fingerprint {
+			skip(key, fmt.Errorf("installed policy proof unavailable"))
+			continue
+		}
+		if err := j.reserveUDPCleanupWindow(key.Anchor, key.Retired, w); err != nil {
+			skip(key, err)
+			continue
+		}
+		view, ok := observed[key.Anchor]
+		if !ok {
+			raw, err := read(key.Anchor)
+			view = observation{ruleFingerprint(raw), err}
+			if err == nil && view.fingerprint != r.Fingerprint {
+				view.err = fmt.Errorf("cleanup readback mismatch")
+			}
+			observed[key.Anchor] = view
+		}
+		if view.err != nil {
+			skip(key, view.err)
+			continue
+		}
+		id, err := newUDPToken()
+		if err != nil {
+			skip(key, err)
+			continue
+		}
+		if w.Inflight {
+			w.Uncertain = saturatingUDPCount(w.Uncertain)
+		}
+		if w.Attempts != ^uint32(0) {
+			w.Attempts++
+		}
+		w.AttemptID = id
+		w.Inflight = true
+		w.Scanned = false // observation is not quiescence
+		attempts = append(attempts, udpCleanupAttempt{Anchor: key.Anchor, Retired: key.Retired, Against: w.Against, ID: id, Number: w.Attempts, Old: cloneUDPInstalledPolicy(old), Current: cloneUDPInstalledPolicy(current)})
+		works = append(works, w)
+	}
+	if len(attempts) == 0 {
+		return nil, errors.Join(failures...)
+	}
+	next := cloneUDPData(j.data)
+	for i, a := range attempts {
+		next.Anchors[a.Anchor].Cleanup[a.Retired] = works[i]
+	}
+	if err := j.save(next); err != nil {
+		return nil, errors.Join(append(failures, err)...)
+	}
+	return attempts, errors.Join(failures...)
+}
+
+// Validate every completion before ANY accounting/backoff mutation. Results must
+// include each begun attempt, even unattempted work (zero,false); a crash leaves
+// durable Inflight which the next fresh attempt records as uncertain. Partial
+// DELETED acknowledgements survive later native/transaction-close errors.
+func (j *udpJournal) finishUDPCleanupBatch(results []udpCleanupResult) error {
+	if j.blocked || j.data.Version != 2 {
+		return fmt.Errorf("cleanup journal unavailable")
+	}
+	if len(results) > udpCleanupBatchLimit {
+		return fmt.Errorf("cleanup completion bound")
+	}
+	seen := map[udpCleanupRequest]bool{}
+	works := make([]udpCleanupWork, len(results))
+	for i, result := range results {
+		a := result.Attempt
+		key := udpCleanupRequest{a.Anchor, a.Retired}
+		if a.Anchor == "" || a.Retired == "" || seen[key] {
+			return fmt.Errorf("invalid or duplicate cleanup completion")
+		}
+		seen[key] = true
+		r := j.data.Anchors[a.Anchor]
+		if r == nil {
+			return fmt.Errorf("missing cleanup anchor")
+		}
+		w, ok := r.Cleanup[a.Retired]
+		if !ok || !w.Inflight || w.Against != a.Against || w.Attempts != a.Number || w.AttemptID != a.ID {
+			return fmt.Errorf("stale cleanup completion")
+		}
+		if ^uint64(0)-w.Deleted < result.Deleted {
+			w.Deleted = ^uint64(0)
+		} else {
+			w.Deleted += result.Deleted
+		}
+		w.Inflight = false
+		w.Scanned = result.CompleteScan && r.Pending == -1 && r.Active >= 0 && r.Active < len(r.History) && r.History[r.Active].Token == a.Against
+		works[i] = w
+	}
+	if len(results) == 0 {
+		return nil
+	}
+	next := cloneUDPData(j.data)
+	for i, result := range results {
+		a := result.Attempt
+		next.Anchors[a.Anchor].Cleanup[a.Retired] = works[i]
+	}
+	if err := j.save(next); err != nil {
+		return err
+	}
+	for i, result := range results {
+		a := result.Attempt
+		j.deferUDPCleanup(a.Anchor, a.Retired, works[i])
+	}
+	return nil
+}
