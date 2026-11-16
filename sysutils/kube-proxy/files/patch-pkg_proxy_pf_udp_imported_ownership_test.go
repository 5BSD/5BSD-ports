--- pkg/proxy/pf/udp_imported_ownership_test.go.orig
+++ pkg/proxy/pf/udp_imported_ownership_test.go
@@ -0,0 +1,66 @@
+package pf
+
+import (
+	"context"
+	"fmt"
+	"strings"
+	"testing"
+	"time"
+
+	v1 "k8s.io/api/core/v1"
+)
+
+// The typed inventory does not export retained match ownership: an imported
+// local-creator state can have exactly the same observable tuple as an owned
+// state. Only K1 can reject that ownership. Model that result, not an invented
+// userspace import flag. This executes no native calls and does not enable the
+// production deletion gate.
+func TestUDPReconciliationImportedLocalCreatorMismatchStaysPending(t *testing.T) {
+	for _, mode := range []udpConditionalMode{udpConditionalDryRun, udpConditionalDelete} {
+		t.Run(fmt.Sprint(mode), func(t *testing.T) {
+			p, e, now := cleanupRuntimeFixture(t)
+			p.udpCleanup.mode = mode // inject future-delete outcome semantics, test only
+			svc, slice := runtimeService(), udpTestSlice()
+			inventories, calls := 0, 0
+			state := runtimeState(73)
+			p.udpCleanup.inventory = func(context.Context) (udpPlanInventory, error) {
+				inventories++
+				return udpPlanInventory{States: []udpObservedState{state}, LocalCreator: state.Creator, Complete: true}, nil
+			}
+			p.udpCleanup.conditional = func(_ context.Context, b udpConditionalBatch) ([]udpConditionalOutcome, error) {
+				calls++
+				if b.Mode != mode || len(b.States) != 1 || b.States[0].ID != state.ID {
+					t.Fatal("local-creator relevant state bypassed exact K1 check")
+				}
+				return []udpConditionalOutcome{udpConditionalMismatch}, nil
+			}
+			p.OnServiceAdd(svc)
+			p.OnEndpointSliceAdd(slice)
+			if err := p.syncProxyRules(); err != nil {
+				t.Fatal(err)
+			}
+			key := strings.TrimPrefix(udpServiceAnchor(p, v1.ProtocolUDP), "cni-rdr/")
+			record := p.udpOwnership.data.Anchors[key]
+			retired := record.History[record.Active].Token
+			p.OnEndpointSliceDelete(slice)
+			for cycle := 1; cycle <= 2; cycle++ {
+				*now = now.Add(time.Minute)
+				if err := p.syncProxyRules(); err != nil {
+					t.Fatal(err)
+				}
+				work := p.udpOwnership.data.Anchors[key].Cleanup[retired]
+				if calls != cycle || inventories != cycle || work.Scanned || work.Inflight || work.Deleted != 0 {
+					t.Fatalf("mismatch lost retry/accounting: calls=%d inventories=%d work=%+v", calls, inventories, work)
+				}
+				if !strings.Contains(p.udpCleanup.status[key], "pending") {
+					t.Fatalf("unresolved relevant state hidden: %q", p.udpCleanup.status[key])
+				}
+			}
+			for _, cmd := range e.calls {
+				if strings.Contains(cmd, "-k ") || strings.Contains(cmd, "-F states") {
+					t.Fatal("broad fallback after ownership mismatch")
+				}
+			}
+		})
+	}
+}
