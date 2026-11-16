--- pkg/proxy/pf/udp_journal_test.go.orig
+++ pkg/proxy/pf/udp_journal_test.go
@@ -0,0 +1,419 @@
+package pf
+
+import (
+	"encoding/json"
+	"errors"
+	"os"
+	"path/filepath"
+	"strings"
+	"syscall"
+	"testing"
+	"time"
+)
+
+const testRules = "match in inet proto udp from any to 10.0.0.1 port 53 rdr-to 10.1.0.2 port 53\n"
+
+func privateJournalTestDir(t *testing.T) string {
+	t.Helper()
+	cwd, err := os.Getwd()
+	if err != nil {
+		t.Fatal(err)
+	}
+	dir, err := os.MkdirTemp(cwd, ".udp-journal-test-")
+	if err != nil {
+		t.Fatal(err)
+	}
+	t.Cleanup(func() { os.RemoveAll(dir) })
+	return dir
+}
+func memoryJournal() (*udpJournal, *[]byte) {
+	var disk []byte
+	j := &udpJournal{data: udpJournalData{Version: 1, Boot: "boot", Anchors: map[string]*udpAnchorRecord{}}}
+	j.persist = func(raw []byte) error { disk = append([]byte(nil), raw...); return nil }
+	return j, &disk
+}
+func restartJournal(t *testing.T, disk []byte) *udpJournal {
+	t.Helper()
+	j, _ := memoryJournal()
+	if err := json.Unmarshal(disk, &j.data); err != nil {
+		t.Fatal(err)
+	}
+	if err := validateUDPJournal(j.data, "boot"); err != nil {
+		t.Fatal(err)
+	}
+	return j
+}
+func TestUDPOwnershipStableUIDAndReappearance(t *testing.T) {
+	j, _ := memoryJournal()
+	active := ""
+	loads := 0
+	read := func() (string, error) { return active, nil }
+	load := func(s string) error { loads++; active = s; return nil }
+	for _, uid := range []string{"uid1", "uid1", "uid2"} {
+		if err := j.apply("kube-svc-test", uid, testRules, read, load); err != nil {
+			t.Fatal(err)
+		}
+	}
+	if loads != 2 || len(j.data.Anchors["kube-svc-test"].History) != 2 {
+		t.Fatal("unchanged rules rotated or UID reuse lost")
+	}
+	token := j.data.Anchors["kube-svc-test"].History[0].Token
+	for _, rules := range []string{"block drop in quick inet proto udp from any to 10.0.0.1 port 53\n", testRules} {
+		if err := j.apply("kube-svc-test", "uid2", rules, read, load); err != nil {
+			t.Fatal(err)
+		}
+	}
+	if len(j.data.Anchors["kube-svc-test"].History) != 4 || j.data.Anchors["kube-svc-test"].History[0].Token != token {
+		t.Fatal("eligible retired history discarded")
+	}
+}
+func TestUDPFailedLoadRetainsDurableIntent(t *testing.T) {
+	j, disk := memoryJournal()
+	read := func() (string, error) { return "", nil }
+	err := j.apply("kube-svc-test", "uid", testRules, read, func(string) error { return errors.New("load failed") })
+	if err == nil || len(*disk) == 0 || j.data.Anchors["kube-svc-test"].Pending != 0 {
+		t.Fatal("failed load lost intent")
+	}
+	next := restartJournal(t, *disk)
+	active := ""
+	if err = next.apply("kube-svc-test", "uid", testRules, func() (string, error) { return active, nil }, func(s string) error { active = s; return nil }); err != nil {
+		t.Fatal(err)
+	}
+	if next.data.Anchors["kube-svc-test"].Pending != -1 {
+		t.Fatal("retry incomplete")
+	}
+}
+func TestUDPCrashAfterCommitRefusesAmbiguousReplay(t *testing.T) {
+	j, disk := memoryJournal()
+	active := ""
+	writes := 0
+	j.persist = func(raw []byte) error {
+		writes++
+		if writes == 2 {
+			return errors.New("directory sync failed")
+		}
+		*disk = append([]byte(nil), raw...)
+		return nil
+	}
+	if err := j.apply("kube-svc-test", "uid", testRules, func() (string, error) { return active, nil }, func(s string) error { active = s; return nil }); err == nil {
+		t.Fatal("expected commit receipt failure")
+	}
+	next := restartJournal(t, *disk)
+	calls := 0
+	if err := next.apply("kube-svc-test", "uid", testRules, func() (string, error) { return active, nil }, func(string) error { calls++; return nil }); err == nil || calls != 0 {
+		t.Fatal("ambiguous pending intent replayed")
+	}
+	if !j.blocked {
+		t.Fatal("uncertain live journal still usable")
+	}
+}
+func TestUDPPersistenceFailurePreventsLoad(t *testing.T) {
+	j, _ := memoryJournal()
+	j.persist = func([]byte) error { return errors.New("disk full") }
+	calls := 0
+	load := func(string) error { calls++; return nil }
+	read := func() (string, error) { return "", nil }
+	for i := 0; i < 2; i++ {
+		if j.apply("kube-svc-test", "uid", testRules, read, load) == nil {
+			t.Fatal("persistence failure ignored")
+		}
+	}
+	if calls != 0 {
+		t.Fatal("load before durable intent")
+	}
+}
+func TestUDPUnknownAndChangedAnchorRefused(t *testing.T) {
+	j, _ := memoryJournal()
+	active := "foreign rules"
+	loads := 0
+	read := func() (string, error) { return active, nil }
+	load := func(s string) error { loads++; active = s; return nil }
+	if j.apply("kube-svc-test", "uid", testRules, read, load) == nil || loads != 0 {
+		t.Fatal("adopted foreign anchor")
+	}
+	active = ""
+	if err := j.apply("kube-svc-test", "uid", testRules, read, load); err != nil {
+		t.Fatal(err)
+	}
+	active += "block all\n"
+	if j.apply("kube-svc-test", "uid", testRules, read, load) == nil || loads != 1 {
+		t.Fatal("overwrote admin change")
+	}
+}
+func TestUDPHistoryBoundPreservesLastInstalled(t *testing.T) {
+	j, _ := memoryJournal()
+	active := ""
+	loads := 0
+	read := func() (string, error) { return active, nil }
+	load := func(s string) error { loads++; active = s; return nil }
+	for i := 0; i < udpHistoryLimit; i++ {
+		uid := strings.Repeat("x", i+1)
+		if err := j.apply("kube-svc-test", uid, testRules, read, load); err != nil {
+			t.Fatal(err)
+		}
+	}
+	before := active
+	if err := j.apply("kube-svc-test", "next", testRules, read, load); err == nil {
+		t.Fatal("history limit ignored")
+	}
+	if active != before || loads != udpHistoryLimit || len(j.data.Anchors["kube-svc-test"].History) != udpHistoryLimit {
+		t.Fatal("history trimmed or rules replaced")
+	}
+}
+func TestUDPDeletionAndRecreationRetainOwners(t *testing.T) {
+	j, _ := memoryJournal()
+	active := ""
+	read := func() (string, error) { return active, nil }
+	load := func(s string) error { active = s; return nil }
+	for _, step := range []struct{ uid, rules string }{{"uid1", testRules}, {"deleted", ""}, {"uid2", testRules}} {
+		if err := j.apply("kube-svc-test", step.uid, step.rules, read, load); err != nil {
+			t.Fatal(err)
+		}
+	}
+	if len(j.data.Anchors["kube-svc-test"].History) != 3 {
+		t.Fatal("deleted generation lost")
+	}
+}
+func TestUDPJournalDiskRecoveryAndLock(t *testing.T) {
+	dir := privateJournalTestDir(t)
+	if err := os.Chmod(dir, 0700); err != nil {
+		t.Fatal(err)
+	}
+	j, err := openUDPJournal(dir, "IPv4", "boot")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if _, err = openUDPJournal(dir, "IPv4", "boot"); err == nil {
+		t.Fatal("second writer acquired journal")
+	}
+	j.lock.Close()
+	if _, err = openUDPJournal(dir, "IPv4", "different-boot"); err == nil {
+		t.Fatal("adopted other boot")
+	}
+	path := filepath.Join(dir, "IPv4.json")
+	if err = os.WriteFile(path, []byte("{broken"), 0600); err != nil {
+		t.Fatal(err)
+	}
+	if _, err = openUDPJournal(dir, "IPv4", "boot"); err == nil {
+		t.Fatal("accepted corrupted journal")
+	}
+}
+func TestUDPJournalRulesKeepOrderingAndNoStateMutation(t *testing.T) {
+	rules := "table <x> const { 10.0.0.1 }\n" + testRules + "block drop out quick inet proto udp from any to 10.0.0.1 port 53\n"
+	labeled := labeledUDPRules(udpRevision{Rules: rules, Token: "test"})
+	if !strings.HasPrefix(labeled, "table <x> const { 10.0.0.1 }\n") || strings.Count(labeled, "label \"test\"") != 2 {
+		t.Fatal("label placement changed policy")
+	}
+}
+
+func TestUDPPendingIntentSupersededBeforeLoad(t *testing.T) {
+	for _, current := range []struct{ uid, rules string }{{"new", testRules}, {"deleted", ""}, {"old", "block drop in quick inet proto udp from any to 10.0.0.1 port 53\n"}} {
+		j, disk := memoryJournal()
+		active := ""
+		read := func() (string, error) { return active, nil }
+		if j.apply("kube-svc-test", "old", testRules, read, func(string) error { return errors.New("failed") }) == nil {
+			t.Fatal("expected load failure")
+		}
+		old := j.data.Anchors["kube-svc-test"].History[0].Token
+		j = restartJournal(t, *disk)
+		calls := 0
+		load := func(s string) error {
+			calls++
+			r := j.data.Anchors["kube-svc-test"]
+			desired := r.History[r.Pending]
+			if desired.UID != current.uid || desired.Rules != canonicalUDPRules(current.rules) || strings.Contains(s, old) {
+				t.Fatal("obsolete intent loaded")
+			}
+			active = s
+			return nil
+		}
+		if err := j.apply("kube-svc-test", current.uid, current.rules, read, load); err != nil {
+			t.Fatal(err)
+		}
+		if calls != 1 || len(j.data.Anchors["kube-svc-test"].History) != 2 {
+			t.Fatal("superseded history lost")
+		}
+	}
+}
+
+func TestUDPAnchorAndByteBoundsDoNotPersistOrLoad(t *testing.T) {
+	j, _ := memoryJournal()
+	writes, loads := 0, 0
+	j.persist = func([]byte) error { writes++; return nil }
+	for i := 0; i < udpAnchorLimit; i++ {
+		j.data.Anchors[strings.Repeat("x", i+1)] = &udpAnchorRecord{}
+	}
+	read := func() (string, error) { return "", nil }
+	load := func(string) error { loads++; return nil }
+	if j.apply("kube-svc-new", "uid", testRules, read, load) == nil {
+		t.Fatal("anchor bound ignored")
+	}
+	j.data.Anchors = map[string]*udpAnchorRecord{}
+	if j.apply("kube-svc-new", "uid", strings.Repeat("x", udpJournalLimit), read, load) == nil {
+		t.Fatal("byte bound ignored")
+	}
+	if writes != 0 || loads != 0 {
+		t.Fatal("mutated after bound hit")
+	}
+}
+
+func TestUDPJournalRejectsUnsafePathsAndFiles(t *testing.T) {
+	root := privateJournalTestDir(t)
+	dir := filepath.Join(root, "private")
+	if err := os.Mkdir(dir, 0700); err != nil {
+		t.Fatal(err)
+	}
+	alias := filepath.Join(root, "alias")
+	if err := os.Symlink(dir, alias); err != nil {
+		t.Fatal(err)
+	}
+	if _, err := openUDPJournal(alias, "IPv4", "boot"); err == nil {
+		t.Fatal("accepted symlink directory")
+	}
+	if err := os.Chmod(dir, 0755); err != nil {
+		t.Fatal(err)
+	}
+	if _, err := openUDPJournal(dir, "IPv4", "boot"); err == nil {
+		t.Fatal("accepted public directory")
+	}
+	os.Chmod(dir, 0700)
+	target := filepath.Join(root, "foreign")
+	os.WriteFile(target, []byte("do not alter"), 0600)
+	os.Symlink(target, filepath.Join(dir, "IPv4.lock"))
+	if _, err := openUDPJournal(dir, "IPv4", "boot"); err == nil {
+		t.Fatal("followed lock symlink")
+	}
+	os.Remove(filepath.Join(dir, "IPv4.lock"))
+	os.Symlink(target, filepath.Join(dir, "IPv4.json"))
+	if _, err := openUDPJournal(dir, "IPv4", "boot"); err == nil {
+		t.Fatal("followed journal symlink")
+	}
+	data, _ := os.ReadFile(target)
+	if string(data) != "do not alter" {
+		t.Fatal("foreign file changed")
+	}
+	journalPath := filepath.Join(dir, "IPv4.json")
+	if err := os.Remove(journalPath); err != nil {
+		t.Fatal(err)
+	}
+	if err := syscall.Mkfifo(journalPath, 0600); err != nil {
+		t.Fatal(err)
+	}
+	// No writer exists: opening a FIFO before checking its type must not hang.
+	done := make(chan error, 1)
+	go func() {
+		j, err := openUDPJournal(dir, "IPv4", "boot")
+		if j != nil {
+			j.lock.Close()
+		}
+		done <- err
+	}()
+	select {
+	case err := <-done:
+		if err == nil {
+			t.Fatal("accepted FIFO journal")
+		}
+	case <-time.After(10 * time.Second):
+		t.Fatal("journal FIFO open blocked before regular-file validation")
+	}
+}
+
+func TestUDPJournalRejectsWritableAncestor(t *testing.T) {
+	root := privateJournalTestDir(t)
+	parent := filepath.Join(root, "replaceable")
+	leaf := filepath.Join(parent, "private")
+	if err := os.Mkdir(parent, 0700); err != nil {
+		t.Fatal(err)
+	}
+	if err := os.Mkdir(leaf, 0700); err != nil {
+		t.Fatal(err)
+	}
+	if err := os.Chmod(parent, 0777); err != nil {
+		t.Fatal(err)
+	}
+	if _, err := openUDPJournal(leaf, "IPv4", "boot"); err == nil {
+		t.Fatal("private leaf in substitutable ancestor accepted")
+	}
+	if _, err := os.Stat(filepath.Join(leaf, "IPv4.lock")); !os.IsNotExist(err) {
+		t.Fatal("unsafe path touched before refusal")
+	}
+}
+
+func TestUDPJournalSerializedBoundaryIncludesNewline(t *testing.T) {
+	j, _ := memoryJournal()
+	data := cloneUDPData(j.data)
+	raw, err := json.MarshalIndent(data, "", "  ")
+	if err != nil {
+		t.Fatal(err)
+	}
+	// Padding the boot string is one-for-one JSON growth for plain ASCII.
+	data.Boot += strings.Repeat("x", udpJournalLimit-len(raw)-1)
+	var persisted []byte
+	j.persist = func(raw []byte) error { persisted = raw; return nil }
+	if err = j.save(data); err != nil || len(persisted) != udpJournalLimit {
+		t.Fatalf("exact serialized limit: %v, %d", err, len(persisted))
+	}
+	data.Boot += "x"
+	persisted = nil
+	if j.save(data) == nil || persisted != nil {
+		t.Fatal("newline exceeded readable journal limit")
+	}
+}
+func TestUDPSupersededIntentBoundNeverLoadsOldRules(t *testing.T) {
+	j, _ := memoryJournal()
+	active := ""
+	read := func() (string, error) { return active, nil }
+	if j.apply("kube-svc-test", "old", testRules, read, func(string) error { return errors.New("failed") }) == nil {
+		t.Fatal("expected failure")
+	}
+	r := j.data.Anchors["kube-svc-test"]
+	for len(r.History) < udpHistoryLimit {
+		r.History = append(r.History, r.History[0])
+	}
+	calls := 0
+	if j.apply("kube-svc-test", "deleted", "", read, func(string) error { calls++; return nil }) == nil || calls != 0 {
+		t.Fatal("bound replayed obsolete generation")
+	}
+}
+
+func TestUDPCancelSupersededIntentPreservesInstalledAndHistory(t *testing.T) {
+	for _, failPersist := range []bool{false, true} {
+		j, disk := memoryJournal()
+		active := ""
+		read := func() (string, error) { return active, nil }
+		if err := j.apply("kube-svc-test", "uid", testRules, read, func(s string) error { active = s; return nil }); err != nil {
+			t.Fatal(err)
+		}
+		installed := active
+		other := strings.ReplaceAll(testRules, "10.1.0.2", "10.1.0.3")
+		if j.apply("kube-svc-test", "uid", other, read, func(string) error { return errors.New("load failed") }) == nil {
+			t.Fatal("expected pending B")
+		}
+		if failPersist {
+			j.persist = func([]byte) error { return errors.New("cancel sync failed") }
+		}
+		calls := 0
+		load := func(string) error { calls++; return nil }
+		err := j.apply("kube-svc-test", "uid", testRules, read, load)
+		r := j.data.Anchors["kube-svc-test"]
+		if calls != 0 || active != installed || len(r.History) != 2 {
+			t.Fatal("cancel changed rules or forgot history")
+		}
+		if failPersist {
+			if err == nil || !j.blocked || r.Pending != 1 {
+				t.Fatal("failed cancel changed memory or allowed mutation")
+			}
+			if j.apply("kube-svc-test", "uid", other, read, load) == nil || calls != 0 {
+				t.Fatal("mutation after uncertain cancel")
+			}
+		} else {
+			if err != nil || r.Pending != -1 {
+				t.Fatalf("cancel failed: %v", err)
+			}
+			restored := restartJournal(t, *disk)
+			if restored.data.Anchors["kube-svc-test"].Pending != -1 || len(restored.data.Anchors["kube-svc-test"].History) != 2 {
+				t.Fatal("cancel did not survive restart")
+			}
+		}
+	}
+}
