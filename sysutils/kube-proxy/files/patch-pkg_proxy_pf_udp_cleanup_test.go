--- pkg/proxy/pf/udp_cleanup_test.go.orig
+++ pkg/proxy/pf/udp_cleanup_test.go
@@ -0,0 +1,438 @@
+package pf
+
+import (
+	"encoding/json"
+	"errors"
+	"testing"
+	"time"
+)
+
+// Non-timing tests advance the injected monotonic clock between API operations.
+func cleanupAdvancingClock(j *udpJournal) {
+	now := time.Now()
+	j.cleanupReadyAt = now
+	j.cleanupClock = func() time.Time { now = now.Add(time.Hour); return now }
+}
+
+// selectionPolicy comes from the selector batch and renders production rules.
+func cleanupJournal(t *testing.T) (*udpJournal, udpInstalledPolicy, udpInstalledPolicy, *string) {
+	t.Helper()
+	old := selectionPolicy("a", "10.244.1.8:8080")
+	current := selectionPolicy("b", "10.244.1.9:8080")
+	observed := labeledUDPRules(old.Revision)
+	j := &udpJournal{data: udpJournalData{Version: 1, Boot: old.Boot, Anchors: map[string]*udpAnchorRecord{old.Anchor: {History: []udpRevision{old.Revision}, Active: 0, Pending: -1, Fingerprint: old.Fingerprint}}}, persist: func([]byte) error { return nil }}
+	if err := j.recordInstalledUDPPolicy(old, func() (string, error) { return observed, nil }); err != nil {
+		t.Fatal(err)
+	}
+	// Model a successfully completed apply, keeping the production capture checks.
+	r := j.data.Anchors[old.Anchor]
+	r.History = append(r.History, current.Revision)
+	r.Active = 1
+	r.Fingerprint = current.Fingerprint
+	observed = labeledUDPRules(current.Revision)
+	if err := j.recordInstalledUDPPolicy(current, func() (string, error) { return observed, nil }); err != nil {
+		t.Fatal(err)
+	}
+	cleanupAdvancingClock(j)
+	return j, old, current, &observed
+}
+func TestUDPCleanupRejectsUncommittedAndForeignProjection(t *testing.T) {
+	for _, name := range []string{"pending", "failed-history", "fingerprint", "boot", "read-error", "read-mismatch"} {
+		t.Run(name, func(t *testing.T) {
+			j, old, current, observed := cleanupJournal(t)
+			p := current
+			r := j.data.Anchors[old.Anchor]
+			read := func() (string, error) { return *observed, nil }
+			switch name {
+			case "pending":
+				r.Pending = 1
+			case "failed-history":
+				p = old
+			case "fingerprint":
+				p.Fingerprint = old.Fingerprint
+			case "boot":
+				p.Boot = "other"
+			case "read-error":
+				read = func() (string, error) { return "", errors.New("read") }
+			case "read-mismatch":
+				*observed = "foreign"
+			}
+			writes := 0
+			j.persist = func([]byte) error { writes++; return nil }
+			if err := j.recordInstalledUDPPolicy(p, read); err == nil || writes != 0 {
+				t.Fatalf("accepted invalid projection or wrote: %v %d", err, writes)
+			}
+		})
+	}
+}
+func TestUDPCleanupPartialOutcomeAndRestart(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	read := func() (string, error) { return *observed, nil }
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err = j.finishUDPCleanup(a, 2, false); err != nil {
+		t.Fatal(err)
+	}
+	a, err = j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	raw, err := json.Marshal(j.data)
+	if err != nil {
+		t.Fatal(err)
+	}
+	var recovered udpJournalData
+	if err = json.Unmarshal(raw, &recovered); err != nil {
+		t.Fatal(err)
+	}
+	if err = validateUDPJournal(recovered, "boot"); err != nil {
+		t.Fatal(err)
+	}
+	j = &udpJournal{data: recovered, persist: func([]byte) error { return nil }}
+	cleanupAdvancingClock(j)
+	b, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if b.Number != a.Number+1 {
+		t.Fatal("attempt replayed")
+	}
+	if err = j.finishUDPCleanup(a, 100, true); err == nil {
+		t.Fatal("stale completion accepted")
+	}
+	w := j.data.Anchors[old.Anchor].Cleanup[old.Revision.Token]
+	if w.Deleted != 2 || w.Uncertain != 1 || w.Scanned {
+		t.Fatalf("lost partial/crash semantics: %+v", w)
+	}
+	if err = j.finishUDPCleanup(b, 1, true); err != nil {
+		t.Fatal(err)
+	}
+	if j.data.Anchors[old.Anchor].Cleanup[old.Revision.Token].Deleted != 3 {
+		t.Fatal("acknowledgement lost")
+	}
+}
+func TestUDPCleanupFreshViewReappearance(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	read := func() (string, error) { return *observed, nil }
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err = j.finishUDPCleanup(a, 1, true); err != nil {
+		t.Fatal(err)
+	}
+	reappeared := selectionPolicy("c", "10.244.1.8:8080")
+	r := j.data.Anchors[old.Anchor]
+	r.History = append(r.History, reappeared.Revision)
+	r.Active = 2
+	r.Fingerprint = reappeared.Fingerprint
+	*observed = labeledUDPRules(reappeared.Revision)
+	// Work cannot run using the stale view even before the capture hook.
+	if _, err = j.beginUDPCleanup(old.Anchor, old.Revision.Token, read); err == nil {
+		t.Fatal("stale view authorized")
+	}
+	if err = j.recordInstalledUDPPolicy(reappeared, read); err != nil {
+		t.Fatal(err)
+	}
+	b, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	selector, err := newUDPSelectionPolicy(b.Current, b.Old)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if got := selector.selectState(selectionState(), 2); got.Kind != "preserve" {
+		t.Fatalf("reappeared endpoint: %+v", got)
+	}
+	w := j.data.Anchors[old.Anchor].Cleanup[old.Revision.Token]
+	if len(j.cleanupRetry) != 1 {
+		t.Fatal("retry map accumulated old generation entries")
+	}
+	if w.Attempts != 1 || w.Deleted != 1 || w.Scanned {
+		t.Fatalf("view reset lost accounting %+v", w)
+	}
+}
+func TestUDPCleanupPersistenceFailureDoesNotRollbackRules(t *testing.T) {
+	j, old, current, observed := cleanupJournal(t)
+	read := func() (string, error) { return *observed, nil }
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	j.persist = func([]byte) error { return errors.New("sync failed") }
+	if err = j.finishUDPCleanup(a, 1, false); err == nil || !j.blocked {
+		t.Fatal("persistence uncertainty not blocked")
+	}
+	r := j.data.Anchors[old.Anchor]
+	if r.History[r.Active] != current.Revision || *observed != labeledUDPRules(current.Revision) {
+		t.Fatal("committed rules rolled back")
+	}
+	if _, err = j.beginUDPCleanup(old.Anchor, old.Revision.Token, read); err == nil {
+		t.Fatal("blocked journal authorized cleanup")
+	}
+}
+func TestUDPCleanupSchemaBoundsAndCopyIsolation(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	bad := cloneUDPData(j.data)
+	bad.Version = 1
+	if err := validateUDPJournal(bad, "boot"); err == nil {
+		t.Fatal("schema1 accepted provenance")
+	}
+	r := j.data.Anchors[old.Anchor]
+	w := r.Cleanup[old.Revision.Token]
+	w.Attempts = ^uint32(0)
+	w.Uncertain = ^uint64(0)
+	w.Inflight = true
+	w.AttemptID = "prior"
+	r.Cleanup[old.Revision.Token] = w
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, func() (string, error) { return *observed, nil })
+	if err != nil {
+		t.Fatal(err)
+	}
+	if a.Number != ^uint32(0) || r.Cleanup[old.Revision.Token].Uncertain != ^uint64(0) {
+		t.Fatal("counter overflow/lifetime retry limit")
+	}
+	copy := cloneUDPData(j.data)
+	p := copy.Anchors[old.Anchor].Installed[old.Revision.Token]
+	p.Backends[0] = p.Frontend
+	if j.data.Anchors[old.Anchor].Installed[old.Revision.Token].Backends[0] == p.Frontend {
+		t.Fatal("projection aliases journal")
+	}
+}
+
+func TestUDPCleanupAtomicPolicyIntentCommit(t *testing.T) {
+	p := selectionPolicy("a", "10.244.1.8:8080")
+	observed := ""
+	loaded := false
+	failLoad := true
+	writes := 0
+	j := &udpJournal{data: udpJournalData{Version: 1, Boot: "boot", Anchors: map[string]*udpAnchorRecord{}}}
+	j.persist = func(raw []byte) error {
+		writes++
+		var d udpJournalData
+		if err := json.Unmarshal(raw, &d); err != nil {
+			return err
+		}
+		if err := validateUDPJournal(d, "boot"); err != nil {
+			return err
+		}
+		r := d.Anchors[p.Anchor]
+		if !loaded && (r.PendingPolicy == nil || len(r.Installed) != 0 || r.Active != -1) {
+			t.Fatal("intent authorized policy before load")
+		}
+		if loaded && (r.PendingPolicy != nil || r.Pending != -1 || len(r.Installed) != 1) {
+			t.Fatal("commit did not atomically publish projection")
+		}
+		return nil
+	}
+	prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+		q := cloneUDPInstalledPolicy(p)
+		q.Revision = rev
+		return q, nil
+	}
+	read := func() (string, error) { return observed, nil }
+	load := func(rules string) error {
+		if failLoad {
+			return errors.New("load failed")
+		}
+		loaded = true
+		observed = rules
+		return nil
+	}
+	if err := j.applyWithUDPPolicy(p.Anchor, p.Revision.UID, p.Revision.Rules, prepare, read, load); err == nil {
+		t.Fatal("load failure lost")
+	}
+	r := j.data.Anchors[p.Anchor]
+	token := r.History[r.Pending].Token
+	if _, ok := r.Installed[token]; ok {
+		t.Fatal("failed load eligible")
+	}
+	raw, _ := json.Marshal(j.data)
+	var d udpJournalData
+	if err := json.Unmarshal(raw, &d); err != nil {
+		t.Fatal(err)
+	}
+	if err := validateUDPJournal(d, "boot"); err != nil {
+		t.Fatal(err)
+	}
+	j.data = d
+	failLoad = false
+	if err := j.applyWithUDPPolicy(p.Anchor, p.Revision.UID, p.Revision.Rules, prepare, read, load); err != nil {
+		t.Fatal(err)
+	}
+	r = j.data.Anchors[p.Anchor]
+	if r.Installed[token].Fingerprint != ruleFingerprint(observed) || writes != 2 {
+		t.Fatalf("intent/commit writes or fingerprint: %d", writes)
+	}
+}
+func TestUDPCleanupCommitSaveFailurePreservesIntentOnly(t *testing.T) {
+	p := selectionPolicy("a", "10.244.1.8:8080")
+	observed := ""
+	writes := 0
+	j := &udpJournal{data: udpJournalData{Version: 1, Boot: "boot", Anchors: map[string]*udpAnchorRecord{}}, persist: func([]byte) error {
+		writes++
+		if writes == 2 {
+			return errors.New("directory sync")
+		}
+		return nil
+	}}
+	prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+		q := cloneUDPInstalledPolicy(p)
+		q.Revision = rev
+		return q, nil
+	}
+	err := j.applyWithUDPPolicy(p.Anchor, p.Revision.UID, p.Revision.Rules, prepare, func() (string, error) { return observed, nil }, func(r string) error { observed = r; return nil })
+	if err == nil || !j.blocked || observed == "" {
+		t.Fatal("expected uncertain committed rules, blocked journal")
+	}
+	r := j.data.Anchors[p.Anchor]
+	if r.PendingPolicy == nil || len(r.Installed) != 0 || r.Active != -1 {
+		t.Fatal("uncertain commit became eligible")
+	}
+}
+func TestUDPCleanupAbsentAndRecreatedLifecycle(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	read := func() (string, error) { return *observed, nil }
+	load := func(r string) error { *observed = r; return nil }
+	absent := func(rev udpRevision) (udpInstalledPolicy, error) {
+		return udpInstalledPolicy{Version: 2, Kind: "absent", Boot: "boot", Anchor: old.Anchor, Revision: rev}, nil
+	}
+	if err := j.applyWithUDPPolicy(old.Anchor, old.Revision.UID, canonicalUDPRules(""), absent, read, load); err != nil {
+		t.Fatal(err)
+	}
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	selector, err := newUDPSelectionPolicy(a.Current, a.Old)
+	if err != nil {
+		t.Fatal(err)
+	}
+	got := selector.selectState(selectionState(), 2)
+	if got.Kind != "conditional-owner-check" || !got.NoRules || got.CurrentToken != "" {
+		t.Fatalf("absent fence wrong: %+v", got)
+	}
+	if err = j.finishUDPCleanup(a, 1, true); err != nil {
+		t.Fatal(err)
+	}
+	recreated := selectionPolicy("d", "10.244.1.8:8080")
+	recreated.Revision.UID = "uid-new"
+	prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+		p := cloneUDPInstalledPolicy(recreated)
+		p.Revision = rev
+		return p, nil
+	}
+	if err = j.applyWithUDPPolicy(old.Anchor, recreated.Revision.UID, recreated.Revision.Rules, prepare, read, load); err != nil {
+		t.Fatal(err)
+	}
+	b, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	selector, err = newUDPSelectionPolicy(b.Current, b.Old)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if got = selector.selectState(selectionState(), 2); got.Kind != "preserve" {
+		t.Fatalf("recreated endpoint not preserved: %+v", got)
+	}
+	for retired := range j.data.Anchors[old.Anchor].Cleanup {
+		if j.data.Anchors[old.Anchor].Installed[retired].Kind == "absent" {
+			t.Fatal("absent mapping scheduled")
+		}
+	}
+}
+
+func TestUDPCleanupMonotonicBackoffAndRestart(t *testing.T) {
+	j, old, _, observed := cleanupJournal(t)
+	now := time.Now()
+	j.cleanupReadyAt = time.Time{}
+	j.cleanupRetry = nil
+	j.cleanupClock = func() time.Time { return now }
+	reads := 0
+	read := func() (string, error) { reads++; return *observed, nil }
+	if _, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read); err == nil || reads != 0 {
+		t.Fatal("restart did not defer before read")
+	}
+	now = now.Add(udpCleanupRestartDelay - time.Nanosecond)
+	if _, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read); err == nil || reads != 0 {
+		t.Fatal("restart deadline bypass")
+	}
+	now = now.Add(time.Nanosecond)
+	a, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err = j.finishUDPCleanup(a, 0, false); err != nil {
+		t.Fatal(err)
+	}
+	if _, err = j.beginUDPCleanup(old.Anchor, old.Revision.Token, read); err == nil || reads != 1 {
+		t.Fatal("busy retry allowed")
+	}
+	now = now.Add(udpCleanupDelay(1))
+	b, err := j.beginUDPCleanup(old.Anchor, old.Revision.Token, read)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if b.ID == a.ID {
+		t.Fatal("attempt identifier replay")
+	}
+	if err = j.finishUDPCleanup(b, 0, true); err != nil {
+		t.Fatal(err)
+	}
+	now = now.Add(time.Hour)
+	if _, err = j.beginUDPCleanup(old.Anchor, old.Revision.Token, read); err == nil {
+		t.Fatal("completed scan repeatedly scheduled")
+	}
+	if udpCleanupDelay(^uint32(0)) != 32*time.Second {
+		t.Fatal("backoff overflow")
+	}
+}
+
+func TestUDPCleanupIntentCancellationNeverPromotesFailedHistory(t *testing.T) {
+	j, old, current, observed := cleanupJournal(t)
+	read := func() (string, error) { return *observed, nil }
+	desired := selectionPolicy("c", "10.244.1.10:8080")
+	prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+		p := cloneUDPInstalledPolicy(desired)
+		p.Revision = rev
+		return p, nil
+	}
+	fail := func(string) error { return errors.New("load failed") }
+	if err := j.applyWithUDPPolicy(old.Anchor, desired.Revision.UID, desired.Revision.Rules, prepare, read, fail); err == nil {
+		t.Fatal("load failure lost")
+	}
+	r := j.data.Anchors[old.Anchor]
+	failed := r.History[r.Pending].Token
+	if r.PendingPolicy == nil {
+		t.Fatal("missing write-ahead policy")
+	}
+	revert := func(rev udpRevision) (udpInstalledPolicy, error) {
+		p := cloneUDPInstalledPolicy(current)
+		p.Revision = rev
+		return p, nil
+	}
+	if err := j.applyWithUDPPolicy(old.Anchor, current.Revision.UID, current.Revision.Rules, revert, read, func(string) error { t.Fatal("unchanged desired rules reloaded"); return nil }); err != nil {
+		t.Fatal(err)
+	}
+	r = j.data.Anchors[old.Anchor]
+	if r.Pending != -1 || r.PendingPolicy != nil {
+		t.Fatal("cancel retained pending projection")
+	}
+	if _, ok := r.Installed[failed]; ok {
+		t.Fatal("cancel promoted failed history")
+	}
+	if err := j.applyWithUDPPolicy(old.Anchor, desired.Revision.UID, desired.Revision.Rules, prepare, read, func(s string) error { *observed = s; return nil }); err != nil {
+		t.Fatal(err)
+	}
+	r = j.data.Anchors[old.Anchor]
+	if r.History[r.Active].Token == failed {
+		t.Fatal("cancelled ownership reused")
+	}
+	if _, ok := r.Installed[failed]; ok {
+		t.Fatal("successful retry inferred failed history installation")
+	}
+}
