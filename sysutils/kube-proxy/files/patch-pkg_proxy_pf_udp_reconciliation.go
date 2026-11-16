--- pkg/proxy/pf/udp_reconciliation.go.orig
+++ pkg/proxy/pf/udp_reconciliation.go
@@ -0,0 +1,279 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"fmt"
+	"net/netip"
+	"sort"
+	"strings"
+	"time"
+
+	v1 "k8s.io/api/core/v1"
+	"k8s.io/kubernetes/pkg/proxy"
+)
+
+// Source integration is not qualification. Changing this gate requires matched
+// K1 kernel/bridge validation and continuous-flow/in-flight evidence review.
+const udpDeletionQualified = false
+const udpCleanupCycleLimit = 10 * time.Second
+const udpCleanupRescanPeriod = 32 * time.Second
+
+type udpReconciliation struct {
+	prefix      netip.Prefix
+	mode        udpConditionalMode
+	inventory   func(context.Context) (udpPlanInventory, error)
+	conditional func(context.Context, udpConditionalBatch) ([]udpConditionalOutcome, error)
+	now         func() time.Time
+	nextCycle   time.Time
+	nextWork    uint64
+	nextRow     uint64
+	unavailable map[string]string // recomputed by current Service reconciliation
+	status      map[string]string // bounded, operator-visible state changes
+	timer       *time.Timer
+	after       func(time.Duration, func()) *time.Timer
+}
+
+func newUDPReconciliation(setting string, journal *udpJournal, family v1.IPFamily, podCIDRs []string) (*udpReconciliation, error) {
+	if setting == "" {
+		return nil, nil
+	}
+	if setting != "observe" && setting != "delete" {
+		return nil, fmt.Errorf("FIVEBSD_PF_UDP_CLEANUP must be observe or delete")
+	}
+	if setting == "delete" && !udpDeletionQualified {
+		return nil, fmt.Errorf("UDP deletion disabled: K1/in-flight qualification incomplete")
+	}
+	if journal == nil {
+		return nil, fmt.Errorf("UDP cleanup requires explicit ownership journal")
+	}
+	var prefix netip.Prefix
+	for _, raw := range podCIDRs {
+		p, err := netip.ParsePrefix(raw)
+		if err != nil || p != p.Masked() || p.Bits() == 0 {
+			return nil, fmt.Errorf("invalid actual node PodCIDR")
+		}
+		if !p.Addr().Is4() {
+			return nil, fmt.Errorf("UDP cleanup requires only IPv4 node PodCIDRs")
+		}
+		if p.Addr().Is4() {
+			if prefix.IsValid() {
+				return nil, fmt.Errorf("ambiguous IPv4 node PodCIDRs")
+			}
+			prefix = p
+		}
+	}
+	if family != v1.IPv4Protocol || !prefix.IsValid() {
+		return nil, fmt.Errorf("UDP cleanup currently requires single-stack IPv4 and actual node PodCIDR")
+	}
+	mode := udpConditionalDryRun
+	if setting == "delete" {
+		mode = udpConditionalDelete
+	}
+	return &udpReconciliation{prefix: prefix, mode: mode, inventory: nativeUDPInventory, conditional: nativeUDPConditional, now: time.Now, after: time.AfterFunc, unavailable: map[string]string{}, status: map[string]string{}}, nil
+}
+
+func (p *Proxier) udpCleanupStatus(anchor, status string) {
+	c := p.udpCleanup
+	if c == nil || c.status[anchor] == status {
+		return
+	}
+	if len(c.status) < udpAnchorLimit || c.status[anchor] != "" {
+		c.status[anchor] = status
+	}
+	p.logger.Info("UDP cleanup status", "anchor", anchor, "status", status, "invalidationVerified", false)
+}
+
+func (p *Proxier) applyUDPPolicy(anchor, uid, rules string, svc proxy.ServicePort, cluster, local []proxy.Endpoint, read func() (string, error), load func(string) error) error {
+	j, c := p.udpOwnership, p.udpCleanup
+	if c == nil {
+		return j.apply(anchor, uid, rules, read, load)
+	}
+	// Unsupported policy still receives normal Service rules. It must not borrow
+	// an old installed projection merely because rendered rules happen to match.
+	template := udpRevision{UID: uid, Rules: canonicalUDPRules(rules), Token: "k8s-udp-" + strings.Repeat("0", 32)}
+	_, err := projectUDPInstalledPolicy(j.data.Boot, anchor, template, p, svc, cluster, local, c.prefix, udpIntentFingerprint)
+	if err != nil {
+		c.unavailable[anchor] = err.Error()
+		p.udpCleanupStatus(anchor, "unsupported policy: "+err.Error())
+		return j.apply(anchor, uid, rules, read, load)
+	}
+	prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+		return projectUDPInstalledPolicy(j.data.Boot, anchor, rev, p, svc, cluster, local, c.prefix, udpIntentFingerprint)
+	}
+	if err = j.applyWithUDPPolicy(anchor, uid, rules, prepare, read, load); err != nil {
+		c.unavailable[anchor] = err.Error()
+		p.udpCleanupStatus(anchor, "policy commit failed: "+err.Error())
+		return err
+	}
+	if previous := c.status[anchor]; previous == "" || strings.Contains(previous, "unsupported") || strings.Contains(previous, "commit failed") {
+		p.udpCleanupStatus(anchor, "installed policy; invalidation unverified")
+	}
+	return nil
+}
+func (p *Proxier) applyUDPAbsence(anchor string, read func() (string, error), load func(string) error) error {
+	j := p.udpOwnership
+	if p.udpCleanup == nil {
+		return j.apply(anchor, "deleted", "", read, load)
+	}
+	prepare := func(rev udpRevision) (udpInstalledPolicy, error) {
+		return newUDPAbsentPolicy(j.data.Boot, anchor, rev, udpIntentFingerprint)
+	}
+	err := j.applyWithUDPPolicy(anchor, "deleted", "", prepare, read, load)
+	if err != nil {
+		p.udpCleanup.unavailable[anchor] = err.Error()
+		p.udpCleanupStatus(anchor, "absence commit failed: "+err.Error())
+	}
+	return err
+}
+
+// Must run under Proxier.mu, after every rule commit/removal in this sync.
+// No goroutine calls journal/native functions; the timer only requests a sync.
+func (p *Proxier) reconcileUDPCleanup(ctx context.Context) error {
+	c, j := p.udpCleanup, p.udpOwnership
+	if c == nil {
+		return nil
+	}
+	if j == nil || j.blocked {
+		return fmt.Errorf("UDP cleanup journal blocked")
+	}
+	now := c.now()
+	if now.Before(c.nextCycle) {
+		return nil
+	}
+	c.nextCycle = now.Add(udpCleanupRescanPeriod)
+	type key struct{ anchor, token string }
+	keys := []key{}
+	for anchor, r := range j.data.Anchors {
+		for token := range r.Cleanup {
+			keys = append(keys, key{anchor, token})
+		}
+	}
+	sort.Slice(keys, func(a, b int) bool {
+		if keys[a].anchor == keys[b].anchor {
+			return keys[a].token < keys[b].token
+		}
+		return keys[a].anchor < keys[b].anchor
+	})
+	if len(keys) == 0 {
+		return nil
+	}
+	ctx, cancel := context.WithTimeout(ctx, udpCleanupCycleLimit)
+	defer cancel()
+	var errs []error
+	requests := []udpCleanupRequest{}
+	start := c.nextWork % uint64(len(keys))
+	count := len(keys)
+	if count > udpPlanWorkLimit {
+		count = udpPlanWorkLimit
+	}
+	c.nextWork = (start + uint64(count)) % uint64(len(keys))
+	for n := 0; n < count; n++ {
+		if ctx.Err() != nil {
+			errs = append(errs, ctx.Err())
+			break
+		}
+		k := keys[(start+uint64(n))%uint64(len(keys))]
+		if why := c.unavailable[k.anchor]; why != "" {
+			p.udpCleanupStatus(k.anchor, "pending unsupported/current commit: "+why)
+			continue
+		}
+		requests = append(requests, udpCleanupRequest{Anchor: k.anchor, Retired: k.token})
+	}
+	read := func(anchor string) (string, error) {
+		raw, err := p.exec.CommandContext(ctx, "pfctl", "-a", "cni-rdr/"+anchor, "-sr").CombinedOutput()
+		return string(raw), err
+	}
+	attempts, beginErr := j.beginUDPCleanupBatch(requests, read)
+	if beginErr != nil {
+		errs = append(errs, beginErr)
+	}
+	work := make([]udpPlanWork, 0, len(attempts))
+	for _, a := range attempts {
+		work = append(work, udpPlanWork{Current: a.Current, Retired: a.Old})
+	}
+	if len(attempts) == 0 {
+		return errors.Join(errs...)
+	}
+	// Obtain local creator and state rows from ONE adapter snapshot, not row inference.
+	snapshot, inventoryErr := c.inventory(ctx)
+	var plan udpCleanupPlan
+	var planErr error
+	if inventoryErr == nil && snapshot.LocalCreator != 0 {
+		plan, planErr = planUDPCleanup(ctx, work, snapshot.LocalCreator, c.mode, c.nextRow, func(context.Context) (udpPlanInventory, error) { return snapshot, nil })
+	} else {
+		planErr = fmt.Errorf("native inventory/local creator unavailable: %v", inventoryErr)
+	}
+	if planErr == nil {
+		c.nextRow = plan.NextRow
+	} else {
+		errs = append(errs, planErr)
+	}
+	results := make([]udpCleanupResult, 0, len(attempts))
+	for i, a := range attempts {
+		var deleted uint64
+		observationComplete := false
+		var callErr error
+		if planErr == nil {
+			w := plan.Work[i]
+			var outcomes []udpConditionalOutcome
+			if len(w.Batch.States) > 0 {
+				if err := ctx.Err(); err != nil {
+					callErr = err
+				} else {
+					outcomes, callErr = c.conditional(ctx, w.Batch)
+				}
+			}
+			deleted, observationComplete = finishUDPPlannedWork(w, outcomes, callErr)
+			if callErr != nil {
+				errs = append(errs, callErr)
+			}
+			status := "pending fresh verification"
+			if w.Reason != "" {
+				status = "pending: " + w.Reason
+			}
+			if callErr != nil {
+				status = "pending conditional call: " + callErr.Error()
+			}
+			if c.mode == udpConditionalDryRun {
+				status = "observation only; deletion disabled; " + status
+			}
+			p.udpCleanupStatus(a.Anchor, status)
+		} else {
+			p.udpCleanupStatus(a.Anchor, "pending inventory/plan failure")
+		}
+		// K1 fencing has not proved in-flight creation quiescent. Never suppress
+		// same-generation retries, even after a complete successful observation.
+		p.logger.V(4).Info("UDP cleanup observation", "anchor", a.Anchor, "snapshotProcessed", observationComplete, "invalidationVerified", false)
+		results = append(results, udpCleanupResult{Attempt: a, Deleted: deleted, CompleteScan: false})
+	}
+	if err := j.finishUDPCleanupBatch(results); err != nil {
+		errs = append(errs, err)
+	}
+	return errors.Join(errs...)
+}
+
+func (p *Proxier) scheduleUDPCleanup() {
+	c := p.udpCleanup
+	if c == nil || p.syncRunner == nil || p.udpOwnership == nil || p.udpOwnership.blocked {
+		return
+	}
+	pending := false
+	for _, r := range p.udpOwnership.data.Anchors {
+		if len(r.Cleanup) > 0 {
+			pending = true
+			break
+		}
+	}
+	if !pending {
+		return
+	}
+	delay := c.nextCycle.Sub(c.now())
+	if delay < time.Second {
+		delay = time.Second
+	}
+	if c.timer != nil {
+		c.timer.Stop()
+	}
+	c.timer = c.after(delay, p.Sync)
+}
