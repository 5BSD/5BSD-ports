--- pkg/proxy/pf/udp_cleanup.go.orig
+++ pkg/proxy/pf/udp_cleanup.go
@@ -0,0 +1,311 @@
+package pf
+
+import (
+	"encoding/json"
+	"fmt"
+	"reflect"
+	"time"
+)
+
+const udpCleanupRestartDelay = 30 * time.Second
+
+// No state IDs, keys, tickets or candidate tuples survive process exit. Counts
+// describe acknowledged replies, never an inventory or permission to replay.
+type udpCleanupWork struct {
+	AttemptID string `json:"attempt_id"`
+	Against   string `json:"against"`
+	Attempts  uint32 `json:"attempts"`
+	Inflight  bool   `json:"inflight"`
+	Scanned   bool   `json:"scanned"`
+	Deleted   uint64 `json:"deleted"`
+	Uncertain uint64 `json:"uncertain"`
+}
+type udpCleanupAttempt struct {
+	Anchor, Retired, Against string
+	ID                       string
+	Number                   uint32
+	Old, Current             udpInstalledPolicy
+}
+
+func validateUDPCleanupRecord(version int, boot, anchor string, r *udpAnchorRecord) error {
+	if version == 1 && (len(r.Installed) != 0 || len(r.Cleanup) != 0 || r.PendingPolicy != nil) {
+		return fmt.Errorf("v1 cannot authorize installed policy")
+	}
+	if r.PendingPolicy != nil {
+		p := *r.PendingPolicy
+		if r.Pending < 0 || r.Pending >= len(r.History) || p.Revision != r.History[r.Pending] || p.Boot != boot || p.Anchor != anchor || p.Fingerprint != udpIntentFingerprint {
+			return fmt.Errorf("invalid pending policy intent")
+		}
+		if err := validateUDPInstalledPolicy(p); err != nil {
+			return err
+		}
+	}
+	for token, p := range r.Installed {
+		if token != p.Revision.Token || p.Boot != boot || p.Anchor != anchor {
+			return fmt.Errorf("installed policy identity mismatch")
+		}
+		if err := validateUDPInstalledPolicy(p); err != nil {
+			return err
+		}
+		found := false
+		for _, rev := range r.History {
+			if rev == p.Revision {
+				found = true
+				break
+			}
+		}
+		if !found {
+			return fmt.Errorf("installed policy missing revision")
+		}
+	}
+	for token, w := range r.Cleanup {
+		if p, ok := r.Installed[token]; !ok || p.Kind != "cluster-ip" {
+			return fmt.Errorf("cleanup lacks installed retired policy")
+		}
+		if _, ok := r.Installed[w.Against]; !ok || token == w.Against || (w.Inflight && (w.Attempts == 0 || w.Scanned || w.AttemptID == "")) {
+			return fmt.Errorf("invalid cleanup view/attempt")
+		}
+	}
+	return nil
+}
+
+// Called only after apply succeeds. Its fresh readback and Active/no-Pending
+// check prevent a failed History intent from becoming cleanup authority. A crash
+// between apply and this save loses eligibility, never invents installation.
+func (j *udpJournal) recordInstalledUDPPolicy(p udpInstalledPolicy, read func() (string, error)) error {
+	if j.blocked {
+		return fmt.Errorf("journal blocked")
+	}
+	if err := validateUDPInstalledPolicy(p); err != nil {
+		return err
+	}
+	r := j.data.Anchors[p.Anchor]
+	if p.Boot != j.data.Boot || r == nil || r.Active < 0 || r.Pending != -1 || r.History[r.Active] != p.Revision || p.Fingerprint != r.Fingerprint {
+		return fmt.Errorf("policy is not committed active revision")
+	}
+	observed, err := read()
+	if err != nil {
+		return err
+	}
+	if ruleFingerprint(observed) != r.Fingerprint {
+		return fmt.Errorf("active policy readback mismatch")
+	}
+	if old, ok := r.Installed[p.Revision.Token]; ok {
+		if !reflect.DeepEqual(old, p) {
+			return fmt.Errorf("installed policy projection is immutable")
+		}
+		return nil
+	}
+	next := cloneUDPData(j.data)
+	next.Version = 2
+	installUDPPolicyInto(&next, p.Anchor, p)
+	return j.save(next)
+}
+
+// Begin must precede a NEW inventory and selector pass. The returned old/current
+// projections are copies; no previously selected keys are returned or replayed.
+// Caller serializes apply/record/begin/native/finish on the existing sync loop.
+func (j *udpJournal) beginUDPCleanup(anchor, retired string, read func() (string, error)) (udpCleanupAttempt, error) {
+	var empty udpCleanupAttempt
+	if j.blocked || j.data.Version != 2 {
+		return empty, fmt.Errorf("cleanup journal unavailable")
+	}
+	r := j.data.Anchors[anchor]
+	if r == nil || r.Active < 0 || r.Pending != -1 {
+		return empty, fmt.Errorf("no stable active view")
+	}
+	w, ok := r.Cleanup[retired]
+	if !ok || w.Against != r.History[r.Active].Token || w.Scanned {
+		return empty, fmt.Errorf("cleanup view unavailable or scan already completed")
+	}
+	current, ok := r.Installed[w.Against]
+	if !ok || current.Fingerprint != r.Fingerprint {
+		return empty, fmt.Errorf("active installed proof unavailable")
+	}
+	if err := j.reserveUDPCleanupWindow(anchor, retired, w); err != nil {
+		return empty, err
+	}
+	observed, err := read()
+	if err != nil {
+		return empty, err
+	}
+	if ruleFingerprint(observed) != r.Fingerprint {
+		return empty, fmt.Errorf("cleanup readback mismatch")
+	}
+	next := cloneUDPData(j.data)
+	if w.Inflight {
+		w.Uncertain = saturatingUDPCount(w.Uncertain)
+	} // restart/abandoned attempt, not a deletion acknowledgement
+	if w.Attempts != ^uint32(0) {
+		w.Attempts++
+	}
+	id, err := newUDPToken()
+	if err != nil {
+		return empty, err
+	}
+	w.AttemptID = id
+	w.Inflight = true
+	w.Scanned = false
+	next.Anchors[anchor].Cleanup[retired] = w
+	if err = j.save(next); err != nil {
+		return empty, err
+	}
+	return udpCleanupAttempt{Anchor: anchor, Retired: retired, Against: w.Against, ID: w.AttemptID, Number: w.Attempts, Old: cloneUDPInstalledPolicy(r.Installed[retired]), Current: cloneUDPInstalledPolicy(current)}, nil
+}
+
+// completeScan is true only after the entire fresh inventory was evaluated and
+// all selected calls completed. Unsupported rows/errors keep it false. It is an
+// observation for this view, never authorization to garbage-collect history.
+// deleted is only acknowledged DELETED replies, including before a later error.
+func (j *udpJournal) finishUDPCleanup(a udpCleanupAttempt, deleted uint64, completeScan bool) error {
+	if j.blocked {
+		return fmt.Errorf("journal blocked")
+	}
+	r := j.data.Anchors[a.Anchor]
+	if r == nil {
+		return fmt.Errorf("missing cleanup anchor")
+	}
+	w, ok := r.Cleanup[a.Retired]
+	if !ok || !w.Inflight || w.Against != a.Against || w.Attempts != a.Number || w.AttemptID != a.ID {
+		return fmt.Errorf("stale cleanup completion")
+	}
+
+	// Preserve partial outcomes even if active generation changed meanwhile.
+	if ^uint64(0)-w.Deleted < deleted {
+		w.Deleted = ^uint64(0)
+	} else {
+		w.Deleted += deleted
+	}
+	w.Inflight = false
+	j.deferUDPCleanup(a.Anchor, a.Retired, w)
+	w.Scanned = completeScan && r.Pending == -1 && r.Active >= 0 && r.History[r.Active].Token == a.Against
+	next := cloneUDPData(j.data)
+	next.Anchors[a.Anchor].Cleanup[a.Retired] = w
+	return j.save(next)
+}
+
+// Zero digest is a schema sentinel for uncommitted intent, never readback proof.
+const udpIntentFingerprint = "0000000000000000000000000000000000000000000000000000000000000000"
+
+func equalUDPPendingPolicy(a, b *udpInstalledPolicy) bool { return reflect.DeepEqual(a, b) }
+func (j *udpJournal) prospectiveUDPPolicy(anchor string, rev udpRevision, prepare func(udpRevision) (udpInstalledPolicy, error)) (*udpInstalledPolicy, error) {
+	if prepare == nil {
+		return nil, nil
+	}
+	p, err := prepare(rev)
+	if err != nil {
+		return nil, err
+	}
+	p.Fingerprint = udpIntentFingerprint
+	if p.Revision != rev || p.Anchor != anchor || p.Boot != j.data.Boot {
+		return nil, fmt.Errorf("prospective policy revision/context mismatch")
+	}
+	if err = validateUDPInstalledPolicy(p); err != nil {
+		return nil, err
+	}
+	p = cloneUDPInstalledPolicy(p)
+	return &p, nil
+}
+func installUDPPolicyInto(next *udpJournalData, anchor string, p udpInstalledPolicy) {
+	next.Version = 2
+	n := next.Anchors[anchor]
+	n.Installed[p.Revision.Token] = cloneUDPInstalledPolicy(p)
+	for token, old := range n.Installed {
+		if token == p.Revision.Token || old.Kind == "absent" {
+			continue
+		}
+		w := n.Cleanup[token]
+		if w.Against != p.Revision.Token {
+			if w.Inflight {
+				w.Uncertain = saturatingUDPCount(w.Uncertain)
+			}
+			w.Against = p.Revision.Token
+			w.Attempts = 0
+			w.AttemptID = ""
+			w.Inflight = false
+			w.Scanned = false
+		}
+		n.Cleanup[token] = w
+	}
+}
+
+func saturatingUDPCount(n uint64) uint64 {
+	if n == ^uint64(0) {
+		return n
+	}
+	return n + 1
+}
+func (j *udpJournal) udpCleanupNow() time.Time {
+	if j.cleanupClock != nil {
+		return j.cleanupClock()
+	}
+	return time.Now()
+}
+func udpCleanupDelay(attempts uint32) time.Duration {
+	if attempts > 5 {
+		attempts = 5
+	}
+	return time.Second * time.Duration(uint32(1)<<attempts)
+}
+
+type udpCleanupRetryWindow struct {
+	Against string
+	Next    time.Time
+}
+
+func udpCleanupRetryKey(anchor, retired string) string { return anchor + "/" + retired }
+func (j *udpJournal) reserveUDPCleanupWindow(anchor, retired string, w udpCleanupWork) error {
+	now := j.udpCleanupNow()
+	if j.cleanupReadyAt.IsZero() {
+		j.cleanupReadyAt = now.Add(udpCleanupRestartDelay)
+	}
+	if now.Before(j.cleanupReadyAt) {
+		return udpCleanupRetryAfter{Delay: j.cleanupReadyAt.Sub(now)}
+	}
+	key := udpCleanupRetryKey(anchor, retired)
+	if window := j.cleanupRetry[key]; window.Against == w.Against && now.Before(window.Next) {
+		return udpCleanupRetryAfter{Delay: window.Next.Sub(now)}
+	}
+	if j.cleanupRetry == nil {
+		j.cleanupRetry = make(map[string]udpCleanupRetryWindow)
+	}
+	// Reserve before readback/inventory so read failures cannot create a busy loop.
+	j.cleanupRetry[key] = udpCleanupRetryWindow{w.Against, now.Add(udpCleanupDelay(w.Attempts))}
+	return nil
+}
+func (j *udpJournal) deferUDPCleanup(anchor, retired string, w udpCleanupWork) {
+	if j.cleanupRetry == nil {
+		j.cleanupRetry = make(map[string]udpCleanupRetryWindow)
+	}
+	j.cleanupRetry[udpCleanupRetryKey(anchor, retired)] = udpCleanupRetryWindow{w.Against, j.udpCleanupNow().Add(udpCleanupDelay(w.Attempts))}
+}
+
+// Callers can schedule the next bounded reconcile without parsing diagnostics.
+type udpCleanupRetryAfter struct{ Delay time.Duration }
+
+func (e udpCleanupRetryAfter) Error() string { return fmt.Sprintf("cleanup deferred for %s", e.Delay) }
+
+// Check final metadata capacity before PF load. This is a serialization bound,
+// not a commit or install receipt. Fingerprints have fixed encoded length.
+func (j *udpJournal) checkUDPCleanupCommitCapacity(anchor string) error {
+	r := j.data.Anchors[anchor]
+	if r.PendingPolicy == nil {
+		return nil
+	}
+	next := cloneUDPData(j.data)
+	n := next.Anchors[anchor]
+	p := cloneUDPInstalledPolicy(*n.PendingPolicy)
+	n.Active = n.Pending
+	n.Pending = -1
+	n.PendingPolicy = nil
+	n.Fingerprint = udpIntentFingerprint
+	installUDPPolicyInto(&next, anchor, p)
+	raw, err := json.MarshalIndent(next, "", "  ")
+	if err != nil {
+		return err
+	}
+	if len(raw)+1 > udpJournalLimit {
+		return fmt.Errorf("UDP committed policy metadata exceeds journal bound before load")
+	}
+	return nil
+}
