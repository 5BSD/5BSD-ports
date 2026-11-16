--- pkg/proxy/pf/udp_cleanup_plan.go.orig
+++ pkg/proxy/pf/udp_cleanup_plan.go
@@ -0,0 +1,221 @@
+package pf
+
+import (
+	"context"
+	"fmt"
+	"net/netip"
+	"reflect"
+)
+
+const (
+	udpPlanWorkLimit  = 64
+	udpPlanRowLimit   = 100000
+	udpPlanIndexLimit = 65536
+	udpPlanCheckLimit = 4096
+)
+
+// Snapshot must be one complete, bounded typed inventory. Complete=false includes
+// truncation or concurrent-enumeration errors. No IDs/cursors survive this call.
+type udpPlanInventory struct {
+	States       []udpObservedState
+	LocalCreator uint32
+	Complete     bool
+}
+type udpPlanWork struct{ Current, Retired udpInstalledPolicy }
+type udpPlannedWork struct {
+	Batch        udpConditionalBatch
+	ScanComplete bool // Only this snapshot, NOT deletion or race-free invalidation.
+	Reason       string
+}
+type udpCleanupPlan struct {
+	Work                   []udpPlannedWork
+	Rows, Checks, Requests int
+	NextRow                uint64 // Volatile fairness hint into the NEXT fresh snapshot, never a state ID.
+}
+type udpPlanTuple struct{ Frontend, Backend netip.AddrPort }
+
+// One invocation obtains at most one snapshot and emits <=64 requests total,
+// grouped by each exact anchor/current fence/retired owner. mode is explicit.
+// Caller rotates work order between retries for fairness; no state-ID cursor.
+func planUDPCleanup(ctx context.Context, work []udpPlanWork, creator uint32, mode udpConditionalMode, startRow uint64,
+	inventory func(context.Context) (udpPlanInventory, error)) (udpCleanupPlan, error) {
+	out := udpCleanupPlan{}
+	if len(work) > udpPlanWorkLimit {
+		return out, fmt.Errorf("cleanup work bound")
+	}
+	out.Work = make([]udpPlannedWork, len(work))
+	fail := func(err error) (udpCleanupPlan, error) {
+		for i := range out.Work {
+			out.Work[i].ScanComplete = false
+			out.Work[i].Reason = err.Error()
+			out.Work[i].Batch.States = nil
+		}
+		out.Requests = 0
+		return out, err
+	}
+	if ctx == nil || inventory == nil || creator == 0 || len(work) == 0 || len(work) > udpPlanWorkLimit || (mode != udpConditionalDelete && mode != udpConditionalDryRun) {
+		return fail(fmt.Errorf("invalid bounded cleanup invocation"))
+	}
+	policies := make([]*udpSelectionPolicy, len(work))
+	index := map[udpPlanTuple][]int{}
+	frontends := map[netip.AddrPort][]int{}
+	seenWork := map[string]bool{}
+	currentByAnchor := map[string]udpInstalledPolicy{}
+	entries := 0
+	for i, w := range work {
+		if err := ctx.Err(); err != nil {
+			return fail(err)
+		}
+		key := w.Current.Anchor + "/" + w.Retired.Revision.Token
+		if seenWork[key] {
+			return fail(fmt.Errorf("duplicate retired work"))
+		}
+		seenWork[key] = true
+		if previous, ok := currentByAnchor[w.Current.Anchor]; ok && !reflect.DeepEqual(previous, w.Current) {
+			return fail(fmt.Errorf("conflicting current anchor views"))
+		}
+		currentByAnchor[w.Current.Anchor] = w.Current
+		p, err := newUDPSelectionPolicy(w.Current, w.Retired)
+		if err != nil {
+			out.Work[i].Reason = err.Error()
+			continue
+		}
+		policies[i] = p
+		out.Work[i].ScanComplete = true
+		out.Work[i].Batch = udpConditionalBatch{Anchor: "cni-rdr/" + w.Current.Anchor, RetiredOwner: w.Retired.Revision.Token, Generation: w.Current.Revision.Token, NoRules: w.Current.Kind == "absent", Mode: mode}
+		if out.Work[i].Batch.NoRules {
+			out.Work[i].Batch.Generation = ""
+		}
+		if w.Retired.Kind == "absent" || w.Current.Revision.Token == w.Retired.Revision.Token {
+			continue
+		}
+		frontends[w.Retired.Frontend] = append(frontends[w.Retired.Frontend], i)
+		for backend := range p.former {
+			entries++
+			if entries > udpPlanIndexLimit {
+				return fail(fmt.Errorf("cleanup index bound"))
+			}
+			tuple := udpPlanTuple{w.Retired.Frontend, backend}
+			index[tuple] = append(index[tuple], i)
+		}
+	}
+	snap, err := inventory(ctx)
+	if err != nil {
+		return fail(fmt.Errorf("inventory: %w", err))
+	}
+	if snap.LocalCreator == 0 || snap.LocalCreator != creator {
+		return fail(fmt.Errorf("inventory creator does not match selection creator"))
+	}
+	if !snap.Complete || len(snap.States) > udpPlanRowLimit {
+		return fail(fmt.Errorf("incomplete or oversized inventory"))
+	}
+	identities := map[[2]uint64]bool{}
+scan:
+	for n := range snap.States {
+		row := (startRow%uint64(len(snap.States)) + uint64(n)) % uint64(len(snap.States))
+		state := snap.States[row]
+		if err := ctx.Err(); err != nil {
+			return fail(err)
+		}
+		out.Rows++
+		// TCP and unrelated IPv6 never make a supported IPv4 UDP work incomplete.
+		if state.Protocol != 17 {
+			continue
+		}
+		frontend, backend := state.Wire.Address[1], state.Stack.Address[1]
+		if state.Direction == 2 {
+			frontend, backend = state.Stack.Address[0], state.Wire.Address[0]
+		}
+		if len(frontends[frontend]) == 0 {
+			continue
+		}
+		relevant := index[udpPlanTuple{frontend, backend}]
+		if !backend.IsValid() || (state.Direction != 1 && state.Direction != 2) {
+			relevant = frontends[frontend]
+		}
+		if len(relevant) == 0 {
+			continue
+		}
+		identity := [2]uint64{state.ID, uint64(state.Creator)}
+		if identities[identity] {
+			return fail(fmt.Errorf("duplicate relevant inventory identity"))
+		}
+		identities[identity] = true
+		for _, i := range relevant {
+			if err := ctx.Err(); err != nil {
+				return fail(err)
+			}
+			out.Checks++
+			if out.Checks > udpPlanCheckLimit {
+				for j := range out.Work {
+					out.Work[j].ScanComplete = false
+					out.Work[j].Reason = "cleanup selection bound"
+				}
+				if out.Requests == 0 {
+					out.NextRow = row
+				}
+				break scan
+			}
+			selected := policies[i].selectState(state, creator)
+			switch selected.Kind {
+			case "preserve":
+				continue
+			case "unsupported":
+				out.Work[i].ScanComplete = false
+				out.Work[i].Reason = selected.Reason
+				continue
+			case "conditional-owner-check":
+			default:
+				return fail(fmt.Errorf("unknown selector outcome"))
+			}
+			if out.Requests >= udpConditionalLimit {
+				out.Work[i].ScanComplete = false
+				out.Work[i].Reason = "conditional request budget exhausted"
+				continue
+			}
+			native, err := udpSelectionBridgeState(state)
+			if err != nil {
+				out.Work[i].ScanComplete = false
+				out.Work[i].Reason = err.Error()
+				continue
+			}
+			out.Work[i].Batch.States = append(out.Work[i].Batch.States, native)
+			out.Requests++
+			out.NextRow = (row + 1) % uint64(len(snap.States))
+		}
+	}
+	// Validate every nonempty batch before exposing ANY requests to a caller.
+	for _, w := range out.Work {
+		if len(w.Batch.States) > 0 {
+			if _, err := encodeUDPConditional(w.Batch); err != nil {
+				return fail(err)
+			}
+		}
+	}
+	return out, nil
+}
+
+// Feed only the exact outcomes from this work's bridge batch. Count acknowledged
+// deletion despite a later transport/close error, but never complete on error,
+// DRYRUN, mismatch, stale, unknown, partial replies or an incomplete scan.
+// ABSENT counts as an observed absent candidate, never an acknowledged deletion.
+func finishUDPPlannedWork(w udpPlannedWork, outcomes []udpConditionalOutcome, bridgeErr error) (deleted uint64, completeScan bool) {
+	if len(outcomes) > len(w.Batch.States) {
+		return 0, false
+	}
+	completeScan = w.ScanComplete && bridgeErr == nil && len(outcomes) == len(w.Batch.States) && w.Batch.Mode == udpConditionalDelete
+	for _, outcome := range outcomes {
+		switch outcome {
+		case udpConditionalDeleted:
+			if w.Batch.Mode == udpConditionalDelete {
+				deleted++
+			} else {
+				completeScan = false
+			}
+		case udpConditionalAbsent:
+		default:
+			completeScan = false
+		}
+	}
+	return
+}
