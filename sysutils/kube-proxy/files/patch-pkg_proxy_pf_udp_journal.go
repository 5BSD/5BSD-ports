--- pkg/proxy/pf/udp_journal.go.orig
+++ pkg/proxy/pf/udp_journal.go
@@ -0,0 +1,440 @@
+package pf
+
+// Ownership preparation only. This file contains no state-deletion operation.
+import (
+	"crypto/rand"
+	"crypto/sha256"
+	"encoding/hex"
+	"encoding/json"
+	"fmt"
+	"io"
+	"os"
+	"path/filepath"
+	"sort"
+	"strings"
+	"syscall"
+	"time"
+)
+
+const udpJournalLimit = 4 << 20
+const udpHistoryLimit = 128
+const udpAnchorLimit = 1024
+
+type udpRevision struct {
+	UID   string `json:"uid"`
+	Rules string `json:"rules"` // canonical effective rules before labels
+	Token string `json:"token"`
+}
+type udpAnchorRecord struct {
+	History       []udpRevision                 `json:"history"`     // includes still-eligible old mappings
+	Active        int                           `json:"active"`      // -1 before first install
+	Pending       int                           `json:"pending"`     // write-ahead intent, -1 when committed
+	Fingerprint   string                        `json:"fingerprint"` // last observed installed filter rules
+	Installed     map[string]udpInstalledPolicy `json:"installed,omitempty"`
+	PendingPolicy *udpInstalledPolicy           `json:"pending_policy,omitempty"`
+	Cleanup       map[string]udpCleanupWork     `json:"cleanup,omitempty"`
+}
+type udpJournalData struct {
+	Version int                         `json:"version"`
+	Boot    string                      `json:"boot"`
+	Anchors map[string]*udpAnchorRecord `json:"anchors"`
+}
+type udpJournal struct {
+	data           udpJournalData
+	persist        func([]byte) error
+	lock           *os.File // held until process exit; no explicit LOCK_UN
+	cleanupReadyAt time.Time
+	cleanupClock   func() time.Time
+	cleanupRetry   map[string]udpCleanupRetryWindow
+	blocked        bool // uncertain persistence must never permit subsequent mutations
+}
+
+func canonicalUDPRules(rules string) string {
+	lines := strings.Split(strings.TrimSpace(rules), "\n")
+	// Endpoint pools are sorted by policyPool. Sorting rules would alter PF policy!
+	for i, line := range lines {
+		lines[i] = strings.TrimSpace(line)
+	}
+	return strings.Join(lines, "\n") + "\n"
+}
+func ruleFingerprint(rules string) string {
+	sum := sha256.Sum256([]byte(rules))
+	return hex.EncodeToString(sum[:])
+}
+func newUDPToken() (string, error) {
+	var b [16]byte
+	if _, err := rand.Read(b[:]); err != nil {
+		return "", err
+	}
+	return "k8s-udp-" + hex.EncodeToString(b[:]), nil
+}
+func labeledUDPRules(rev udpRevision) string {
+	var out strings.Builder
+	for _, line := range strings.Split(strings.TrimSuffix(rev.Rules, "\n"), "\n") {
+		if strings.HasPrefix(line, "match ") || strings.HasPrefix(line, "block ") {
+			line += " label \"" + rev.Token + "\""
+		}
+		out.WriteString(line)
+		out.WriteByte('\n')
+	}
+	return out.String()
+}
+func cloneUDPData(data udpJournalData) udpJournalData {
+	copy := udpJournalData{Version: data.Version, Boot: data.Boot, Anchors: make(map[string]*udpAnchorRecord)}
+	for key, r := range data.Anchors {
+		c := *r
+		c.History = append([]udpRevision(nil), r.History...)
+		if r.PendingPolicy != nil {
+			p := cloneUDPInstalledPolicy(*r.PendingPolicy)
+			c.PendingPolicy = &p
+		}
+		c.Installed = make(map[string]udpInstalledPolicy, len(r.Installed))
+		for k, p := range r.Installed {
+			c.Installed[k] = cloneUDPInstalledPolicy(p)
+		}
+		c.Cleanup = make(map[string]udpCleanupWork, len(r.Cleanup))
+		for k, w := range r.Cleanup {
+			c.Cleanup[k] = w
+		}
+		copy.Anchors[key] = &c
+	}
+	return copy
+}
+func (j *udpJournal) save(next udpJournalData) error {
+	if j.blocked {
+		return fmt.Errorf("UDP ownership journal requires operator recovery after uncertain persistence")
+	}
+	raw, err := json.MarshalIndent(next, "", "  ")
+	if err != nil {
+		return err
+	}
+	raw = append(raw, '\n')
+	if len(raw) > udpJournalLimit {
+		return fmt.Errorf("UDP journal byte bound reached; preserve history, operator recovery required")
+	}
+	if err = j.persist(raw); err != nil {
+		j.blocked = true
+		return fmt.Errorf("persist UDP ownership: %w", err)
+	}
+	j.data = next
+	return nil
+}
+func validateUDPJournal(data udpJournalData, boot string) error {
+	if (data.Version != 1 && data.Version != 2) || data.Boot != boot || data.Anchors == nil {
+		return fmt.Errorf("UDP journal schema/boot identity mismatch; preserve journal for operator recovery")
+	}
+	if len(data.Anchors) > udpAnchorLimit {
+		return fmt.Errorf("UDP journal anchor bound exceeded")
+	}
+	tokens := map[string]bool{}
+	for anchor, r := range data.Anchors {
+		if !strings.HasPrefix(anchor, "kube-svc-") || strings.ContainsAny(anchor, "/\x00\n") || r == nil || len(r.History) == 0 || len(r.History) > udpHistoryLimit {
+			return fmt.Errorf("invalid UDP journal anchor/history")
+		}
+		if r.Active < -1 || r.Active >= len(r.History) || r.Pending < -1 || r.Pending >= len(r.History) || len(r.Fingerprint) != 64 {
+			return fmt.Errorf("invalid UDP journal indexes/fingerprint")
+		}
+		if err := validateUDPCleanupRecord(data.Version, data.Boot, anchor, r); err != nil {
+			return err
+		}
+		for _, rev := range r.History {
+			if rev.UID == "" || len(rev.Token) != 40 || !strings.HasPrefix(rev.Token, "k8s-udp-") || tokens[rev.Token] || canonicalUDPRules(rev.Rules) != rev.Rules {
+				return fmt.Errorf("invalid or reused UDP generation")
+			}
+			if _, err := hex.DecodeString(rev.Token[8:]); err != nil {
+				return err
+			}
+			tokens[rev.Token] = true
+		}
+	}
+	return nil
+}
+
+// Durable replacement: file sync, atomic rename, directory sync. Any error
+// poisons this process's journal because rename may already have succeeded.
+func persistUDPJournal(path string, raw []byte) error {
+	dir := filepath.Dir(path)
+	f, err := os.CreateTemp(dir, ".udp-journal-")
+	if err != nil {
+		return err
+	}
+	name := f.Name()
+	defer os.Remove(name)
+	if _, err = f.Write(raw); err != nil {
+		f.Close()
+		return err
+	}
+	if err = f.Sync(); err != nil {
+		f.Close()
+		return err
+	}
+	if err = f.Close(); err != nil {
+		return err
+	}
+	if err = os.Rename(name, path); err != nil {
+		return err
+	}
+	d, err := os.Open(dir)
+	if err != nil {
+		return err
+	}
+	defer d.Close()
+	return d.Sync()
+}
+
+// Every ancestor must be immutable to less-trusted users. A private leaf alone
+// does not prevent its writable parent from substituting the entire directory.
+func validateUDPAncestors(dir string) error {
+	for parent := filepath.Dir(dir); ; parent = filepath.Dir(parent) {
+		info, err := os.Lstat(parent)
+		if err != nil {
+			return err
+		}
+		st, ok := info.Sys().(*syscall.Stat_t)
+		if !ok || !info.IsDir() || info.Mode().Perm()&0022 != 0 || (st.Uid != 0 && st.Uid != uint32(os.Geteuid())) {
+			return fmt.Errorf("untrusted UDP journal ancestor: %s", parent)
+		}
+		if parent == string(filepath.Separator) {
+			return nil
+		}
+	}
+}
+
+func openUDPJournal(dir, family, boot string) (*udpJournal, error) {
+	if !filepath.IsAbs(dir) || filepath.Clean(dir) != dir {
+		return nil, fmt.Errorf("absolute clean UDP journal directory required")
+	}
+	// The operator provisions the private directory; do not traverse/create an
+	// untrusted directory tree or silently select another persistence location.
+	if err := validateUDPAncestors(dir); err != nil {
+		return nil, err
+	}
+	resolved, err := filepath.EvalSymlinks(dir)
+	if err != nil {
+		return nil, err
+	}
+	if resolved != dir {
+		return nil, fmt.Errorf("UDP journal path must not traverse symlinks")
+	}
+	info, err := os.Lstat(dir)
+	if err != nil {
+		return nil, err
+	}
+	st, ok := info.Sys().(*syscall.Stat_t)
+	if !ok || !info.IsDir() || info.Mode().Perm() != 0700 || st.Uid != uint32(os.Geteuid()) {
+		return nil, fmt.Errorf("UDP journal directory must be owned mode 0700")
+	}
+	lock, err := os.OpenFile(filepath.Join(dir, family+".lock"), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
+	if err != nil {
+		return nil, err
+	}
+	lockInfo, staterr := lock.Stat()
+	if staterr != nil {
+		lock.Close()
+		return nil, staterr
+	}
+	lockStat, ok := lockInfo.Sys().(*syscall.Stat_t)
+	if !ok || !lockInfo.Mode().IsRegular() || lockInfo.Mode().Perm() != 0600 || lockStat.Uid != uint32(os.Geteuid()) {
+		lock.Close()
+		return nil, fmt.Errorf("UDP journal lock must be owned mode 0600")
+	}
+	if err = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
+		lock.Close()
+		return nil, err
+	}
+	good := false
+	defer func() {
+		if !good {
+			lock.Close()
+		}
+	}()
+	path := filepath.Join(dir, family+".json")
+	data := udpJournalData{Version: 1, Boot: boot, Anchors: map[string]*udpAnchorRecord{}}
+	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
+	if err == nil {
+		info, staterr := f.Stat()
+		if staterr != nil {
+			f.Close()
+			return nil, staterr
+		}
+		st, ok := info.Sys().(*syscall.Stat_t)
+		if !ok || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 || st.Uid != uint32(os.Geteuid()) {
+			f.Close()
+			return nil, fmt.Errorf("UDP journal file must be owned mode 0600")
+		}
+		raw, readerr := io.ReadAll(io.LimitReader(f, udpJournalLimit+1))
+		f.Close()
+		if readerr != nil {
+			return nil, readerr
+		}
+		if len(raw) > udpJournalLimit {
+			return nil, fmt.Errorf("UDP journal too large")
+		}
+		decoder := json.NewDecoder(strings.NewReader(string(raw)))
+		decoder.DisallowUnknownFields()
+		if err = decoder.Decode(&data); err != nil {
+			return nil, err
+		}
+		var trailing interface{}
+		if decoder.Decode(&trailing) != io.EOF {
+			return nil, fmt.Errorf("trailing UDP journal data")
+		}
+		if err = validateUDPJournal(data, boot); err != nil {
+			return nil, err
+		}
+	} else if !os.IsNotExist(err) {
+		return nil, err
+	}
+	j := &udpJournal{data: data, lock: lock, cleanupReadyAt: time.Now().Add(udpCleanupRestartDelay), persist: func(raw []byte) error { return persistUDPJournal(path, raw) }}
+	if err = j.save(data); err != nil {
+		return nil, err
+	}
+	good = true
+	return j, nil
+}
+
+// apply establishes exclusive active-rule evidence before any mutation. Pending
+// intent with an unknown post-crash fingerprint is deliberately NOT replayed.
+// Deletion remains disabled; all historical ownership is retained indefinitely.
+func (j *udpJournal) apply(anchor, uid, rules string, read func() (string, error), load func(string) error) error {
+	return j.applyWithUDPPolicy(anchor, uid, rules, nil, read, load)
+}
+
+// prepare binds prospective policy to the allocated revision before any PF load.
+// Its returned projection is intent only until final readback and commit save.
+func (j *udpJournal) applyWithUDPPolicy(anchor, uid, rules string, prepare func(udpRevision) (udpInstalledPolicy, error), read func() (string, error), load func(string) error) error {
+	if len(rules) > udpJournalLimit {
+		return fmt.Errorf("UDP rule program exceeds journal bound")
+	}
+	if j.blocked {
+		return fmt.Errorf("UDP ownership persistence uncertain; operator recovery required")
+	}
+	observed, err := read()
+	if err != nil {
+		return err
+	}
+	fingerprint := ruleFingerprint(observed)
+	r := j.data.Anchors[anchor]
+	if r == nil {
+		if strings.TrimSpace(observed) != "" {
+			return fmt.Errorf("refuse unjournaled active UDP anchor %s", anchor)
+		}
+		if len(j.data.Anchors) >= udpAnchorLimit {
+			return fmt.Errorf("UDP journal anchor bound reached")
+		}
+	} else if r.Fingerprint != fingerprint {
+		return fmt.Errorf("UDP anchor %s changed or commit outcome ambiguous; preserve journal for operator recovery", anchor)
+	}
+	rules = canonicalUDPRules(rules)
+	if uid == "" {
+		return fmt.Errorf("UDP ownership requires Service UID")
+	}
+	next := cloneUDPData(j.data)
+	n := next.Anchors[anchor]
+	if n == nil {
+		n = &udpAnchorRecord{Active: -1, Pending: -1, Fingerprint: fingerprint}
+		next.Anchors[anchor] = n
+	}
+	// Never replay an obsolete desired configuration. Retain its ownership
+	// record, but durably supersede/cancel the pending intent before loading.
+	if n.Pending < 0 || n.History[n.Pending].UID != uid || n.History[n.Pending].Rules != rules {
+		if n.Active >= 0 && n.History[n.Active].UID == uid && n.History[n.Active].Rules == rules {
+			if n.Pending >= 0 {
+				n.Pending = -1
+				n.PendingPolicy = nil
+				return j.save(next)
+			}
+			if prepare != nil {
+				p, e := prepare(n.History[n.Active])
+				if e != nil {
+					return e
+				}
+				p.Fingerprint = fingerprint
+				return j.recordInstalledUDPPolicy(p, read)
+			}
+			return nil
+		}
+		if len(n.History) >= udpHistoryLimit {
+			return fmt.Errorf("UDP generation history bound reached; never discard eligible retired owners")
+		}
+		token, err := newUDPToken()
+		if err != nil {
+			return err
+		}
+		n.History = append(n.History, udpRevision{UID: uid, Rules: rules, Token: token})
+		n.Pending = len(n.History) - 1
+		n.PendingPolicy, err = j.prospectiveUDPPolicy(anchor, n.History[n.Pending], prepare)
+		if err != nil {
+			return err
+		}
+		if n.PendingPolicy != nil {
+			next.Version = 2
+		}
+		if err = j.save(next); err != nil {
+			return err
+		}
+	}
+	pending := j.data.Anchors[anchor].Pending
+	// Reused intents (including migrated v1) must bind today's requested metadata
+	// before loading. A failed save cannot publish policy eligibility.
+	desired, err := j.prospectiveUDPPolicy(anchor, j.data.Anchors[anchor].History[pending], prepare)
+	if err != nil {
+		return err
+	}
+	if !equalUDPPendingPolicy(desired, j.data.Anchors[anchor].PendingPolicy) {
+		next = cloneUDPData(j.data)
+		next.Anchors[anchor].PendingPolicy = desired
+		if desired != nil {
+			next.Version = 2
+		}
+		if err = j.save(next); err != nil {
+			return err
+		}
+	}
+	if err = j.checkUDPCleanupCommitCapacity(anchor); err != nil {
+		return err
+	}
+	if err = load(labeledUDPRules(j.data.Anchors[anchor].History[pending])); err != nil {
+		return err
+	}
+	observed, err = read()
+	if err != nil {
+		j.blocked = true
+		return fmt.Errorf("committed UDP rules need evidence: %w", err)
+	}
+	token := j.data.Anchors[anchor].History[pending].Token
+	if (strings.TrimSpace(j.data.Anchors[anchor].History[pending].Rules) != "" && !strings.Contains(observed, "label \""+token+"\"")) || (strings.TrimSpace(j.data.Anchors[anchor].History[pending].Rules) == "" && strings.TrimSpace(observed) != "") {
+		j.blocked = true
+		return fmt.Errorf("committed UDP generation label missing")
+	}
+	for _, line := range strings.Split(strings.TrimSpace(observed), "\n") {
+		if line != "" && !strings.Contains(line, "label \""+token+"\"") {
+			j.blocked = true
+			return fmt.Errorf("unowned rule appeared in committed UDP anchor")
+		}
+	}
+	next = cloneUDPData(j.data)
+	n = next.Anchors[anchor]
+	n.Active = pending
+	n.Pending = -1
+	n.Fingerprint = ruleFingerprint(observed)
+	if n.PendingPolicy != nil {
+		p := cloneUDPInstalledPolicy(*n.PendingPolicy)
+		p.Fingerprint = n.Fingerprint
+		installUDPPolicyInto(&next, anchor, p)
+	}
+	n.PendingPolicy = nil
+	if err = j.save(next); err != nil {
+		return err
+	}
+
+	return nil
+}
+func (j *udpJournal) anchors() []string {
+	keys := make([]string, 0, len(j.data.Anchors))
+	for key := range j.data.Anchors {
+		keys = append(keys, key)
+	}
+	sort.Strings(keys)
+	return keys
+}
