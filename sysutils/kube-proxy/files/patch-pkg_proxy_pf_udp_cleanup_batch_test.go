--- pkg/proxy/pf/udp_cleanup_batch_test.go.orig
+++ pkg/proxy/pf/udp_cleanup_batch_test.go
@@ -0,0 +1,233 @@
+package pf
+
+import (
+	"encoding/json"
+	"errors"
+	"fmt"
+	"reflect"
+	"sort"
+	"testing"
+	"time"
+)
+
+func cleanupBatchFixture(t *testing.T, anchors, revisions int) (*udpJournal, []udpCleanupRequest, map[string]string, *time.Time) {
+	t.Helper()
+	observed := map[string]string{}
+	j := &udpJournal{data: udpJournalData{Version: 1, Boot: "boot", Anchors: map[string]*udpAnchorRecord{}}, persist: func([]byte) error { return nil }}
+	for a := 0; a < anchors; a++ {
+		anchor := fmt.Sprintf("kube-svc-batch-%d", a)
+		for generation := 0; generation < revisions; generation++ {
+			p := selectionPolicy("a", fmt.Sprintf("10.244.1.%d:8080", 8+generation))
+			p.Anchor = anchor
+			prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+				q := cloneUDPInstalledPolicy(p)
+				q.Revision = rev
+				return q, nil
+			}
+			if err := j.applyWithUDPPolicy(anchor, p.Revision.UID, p.Revision.Rules, prepare, func() (string, error) { return observed[anchor], nil }, func(rules string) error { observed[anchor] = rules; return nil }); err != nil {
+				t.Fatal(err)
+			}
+		}
+	}
+	var requests []udpCleanupRequest
+	for _, anchor := range j.anchors() {
+		var retired []string
+		for token := range j.data.Anchors[anchor].Cleanup {
+			retired = append(retired, token)
+		}
+		sort.Strings(retired)
+		for _, token := range retired {
+			requests = append(requests, udpCleanupRequest{anchor, token})
+		}
+	}
+	now := time.Now()
+	j.cleanupReadyAt = now
+	j.cleanupClock = func() time.Time { return now }
+	return j, requests, observed, &now
+}
+func batchCompletions(attempts []udpCleanupAttempt) []udpCleanupResult {
+	out := make([]udpCleanupResult, len(attempts))
+	for i, a := range attempts {
+		out[i] = udpCleanupResult{Attempt: a, Deleted: uint64(i % 3), CompleteScan: false}
+	}
+	return out
+}
+
+func TestUDPCleanupBatchWritesAndReadbacksBounded(t *testing.T) {
+	//64 retired revisions across2 anchors: precisely2 durable writes for a full
+	// cycle, rather than64 intent and64 completion journal rewrites.
+	j, keys, observed, _ := cleanupBatchFixture(t, 2, 33)
+	writes := 0
+	reads := map[string]int{}
+	j.persist = func(raw []byte) error {
+		writes++
+		var data udpJournalData
+		if err := json.Unmarshal(raw, &data); err != nil {
+			return err
+		}
+		return validateUDPJournal(data, "boot")
+	}
+	attempts, err := j.beginUDPCleanupBatch(keys, func(anchor string) (string, error) { reads[anchor]++; return observed[anchor], nil })
+	if err != nil || len(attempts) != 64 || writes != 1 || len(reads) != 2 {
+		t.Fatalf("begin count/write/read: %d %d %+v %v", len(attempts), writes, reads, err)
+	}
+	seen := map[string]bool{}
+	for _, a := range attempts {
+		if seen[a.ID] || a.ID == "" {
+			t.Fatal("reused attempt nonce")
+		}
+		seen[a.ID] = true
+	}
+	for _, n := range reads {
+		if n != 1 {
+			t.Fatal("readback repeated per retired revision")
+		}
+	}
+	if err = j.finishUDPCleanupBatch(batchCompletions(attempts)); err != nil {
+		t.Fatal(err)
+	}
+	if writes != 2 {
+		t.Fatalf("cycle writes=%d", writes)
+	}
+	for i, a := range attempts {
+		w := j.data.Anchors[a.Anchor].Cleanup[a.Retired]
+		if w.Inflight || w.Deleted != uint64(i%3) {
+			t.Fatal("partial outcomes not retained")
+		}
+	}
+}
+func TestUDPCleanupBatchStructuralAndCompletionAtomicity(t *testing.T) {
+	j, keys, observed, _ := cleanupBatchFixture(t, 2, 3)
+	writes, reads := 0, 0
+	j.persist = func([]byte) error { writes++; return nil }
+	read := func(anchor string) (string, error) { reads++; return observed[anchor], nil }
+	if _, err := j.beginUDPCleanupBatch([]udpCleanupRequest{keys[0], keys[0]}, read); err == nil || writes != 0 || reads != 0 || len(j.cleanupRetry) != 0 {
+		t.Fatal("duplicate batch had side effects")
+	}
+	oversized := make([]udpCleanupRequest, udpCleanupBatchLimit+1)
+	if _, err := j.beginUDPCleanupBatch(oversized, read); err == nil || writes != 0 || reads != 0 {
+		t.Fatal("oversized batch had side effects")
+	}
+	attempts, err := j.beginUDPCleanupBatch(keys, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	before := cloneUDPData(j.data)
+	backoff := map[string]udpCleanupRetryWindow{}
+	for k, v := range j.cleanupRetry {
+		backoff[k] = v
+	}
+	results := batchCompletions(attempts)
+	results[len(results)-1].Attempt.ID = "stale"
+	if err = j.finishUDPCleanupBatch(results); err == nil || writes != 1 || !reflect.DeepEqual(j.data, before) || !reflect.DeepEqual(j.cleanupRetry, backoff) {
+		t.Fatal("late invalid completion partially mutated batch")
+	}
+	results = batchCompletions(attempts)
+	results = append(results, results[0])
+	if err = j.finishUDPCleanupBatch(results); err == nil || writes != 1 {
+		t.Fatal("duplicate completion accepted")
+	}
+}
+func TestUDPCleanupBatchMixedAdmissionAndFailedAnchor(t *testing.T) {
+	j, keys, observed, _ := cleanupBatchFixture(t, 2, 3)
+	writes := 0
+	reads := map[string]int{}
+	j.persist = func([]byte) error { writes++; return nil }
+	attempts, err := j.beginUDPCleanupBatch(keys, func(anchor string) (string, error) {
+		reads[anchor]++
+		if anchor == keys[0].Anchor {
+			return "", errors.New("read failed")
+		}
+		return observed[anchor], nil
+	})
+	if err == nil || len(attempts) != 2 || writes != 1 || reads[keys[0].Anchor] != 1 {
+		t.Fatalf("mixed admission: %d %d %+v %v", len(attempts), writes, reads, err)
+	}
+	for _, a := range attempts {
+		if a.Anchor == keys[0].Anchor {
+			t.Fatal("failed anchor authorized")
+		}
+	}
+	if len(j.cleanupRetry) != 4 {
+		t.Fatal("failed readback did not reserve per-work retry")
+	}
+	if err = j.finishUDPCleanupBatch(batchCompletions(attempts)); err != nil {
+		t.Fatal(err)
+	}
+	attempts, err = j.beginUDPCleanupBatch(keys, func(anchor string) (string, error) { t.Fatal("backoff bypassed"); return observed[anchor], nil })
+	if err == nil || len(attempts) != 0 || writes != 2 {
+		t.Fatal("undue batch wrote journal")
+	}
+}
+func TestUDPCleanupBatchPersistenceFailurePoisoning(t *testing.T) {
+	for _, phase := range []string{"begin", "finish"} {
+		t.Run(phase, func(t *testing.T) {
+			j, keys, observed, _ := cleanupBatchFixture(t, 2, 3)
+			sentinel := errors.New("sync uncertain")
+			read := func(anchor string) (string, error) { return observed[anchor], nil }
+			if phase == "begin" {
+				before := cloneUDPData(j.data)
+				j.persist = func([]byte) error { return sentinel }
+				attempts, err := j.beginUDPCleanupBatch(keys, read)
+				if !errors.Is(err, sentinel) || len(attempts) != 0 || !j.blocked || !reflect.DeepEqual(before, j.data) {
+					t.Fatal("failed intent exposed attempts")
+				}
+			} else {
+				attempts, err := j.beginUDPCleanupBatch(keys, read)
+				if err != nil {
+					t.Fatal(err)
+				}
+				before := cloneUDPData(j.data)
+				j.persist = func([]byte) error { return sentinel }
+				if err = j.finishUDPCleanupBatch(batchCompletions(attempts)); !errors.Is(err, sentinel) || !j.blocked || !reflect.DeepEqual(before, j.data) {
+					t.Fatal("failed completion changed durable view")
+				}
+			}
+		})
+	}
+}
+func TestUDPCleanupBatchRestartAndObservationReopen(t *testing.T) {
+	j, keys, observed, now := cleanupBatchFixture(t, 2, 3)
+	read := func(anchor string) (string, error) { return observed[anchor], nil }
+	attempts, err := j.beginUDPCleanupBatch(keys, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	results := batchCompletions(attempts)
+	for i := range results {
+		results[i].CompleteScan = true
+	}
+	if err = j.finishUDPCleanupBatch(results); err != nil {
+		t.Fatal(err)
+	}
+	*now = now.Add(time.Minute)
+	writes := 0
+	j.persist = func([]byte) error { writes++; return nil }
+	next, err := j.beginUDPCleanupBatch(keys, read)
+	if err != nil || writes != 1 || len(next) != len(keys) {
+		t.Fatal("observation reopen required extra save", err)
+	}
+	raw, err := json.Marshal(j.data)
+	if err != nil {
+		t.Fatal(err)
+	}
+	var data udpJournalData
+	if err = json.Unmarshal(raw, &data); err != nil {
+		t.Fatal(err)
+	}
+	if err = validateUDPJournal(data, "boot"); err != nil {
+		t.Fatal(err)
+	}
+	recovered := &udpJournal{data: data, persist: func([]byte) error { return nil }}
+	cleanupAdvancingClock(recovered)
+	again, err := recovered.beginUDPCleanupBatch(keys, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	for i, a := range again {
+		w := recovered.data.Anchors[a.Anchor].Cleanup[a.Retired]
+		if a.ID == next[i].ID || w.Uncertain != 1 || w.Scanned || w.Deleted != results[i].Deleted {
+			t.Fatalf("crash/reopen lost semantics: %+v", w)
+		}
+	}
+}
