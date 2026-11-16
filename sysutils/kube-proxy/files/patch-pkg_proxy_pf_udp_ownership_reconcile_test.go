--- pkg/proxy/pf/udp_ownership_reconcile_test.go.orig
+++ pkg/proxy/pf/udp_ownership_reconcile_test.go
@@ -0,0 +1,71 @@
+package pf
+
+import (
+	v1 "k8s.io/api/core/v1"
+	"strings"
+	"testing"
+)
+
+func TestUDPOwnershipFullReconcileLifecycle(t *testing.T) {
+	t.Setenv("FIVEBSD_PF_JOURNAL_DIR", "")
+	p, e, _ := newUDPTestProxier(t)
+	j, _ := memoryJournal()
+	p.udpOwnership = j
+	svc := udpTestService()
+	svc.UID = "uid1"
+	p.OnServiceAdd(svc)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+	key := strings.TrimPrefix(anchor, "cni-rdr/")
+	first := e.rules[anchor]
+	count := len(j.data.Anchors[key].History)
+	if !strings.Contains(first, "label \"k8s-udp-") {
+		t.Fatal("empty policy lacks generation fence")
+	}
+	e.calls = nil
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	for _, call := range e.calls {
+		if strings.Contains(call, "-f -") {
+			t.Fatal("unchanged generation reloaded")
+		}
+	}
+	if len(j.data.Anchors[key].History) != count {
+		t.Fatal("unchanged generation rotated")
+	}
+	slice := udpTestSlice()
+	p.OnEndpointSliceAdd(slice)
+	e.fail = "-f -"
+	if p.syncProxyRules() == nil {
+		t.Fatal("failed transaction ignored")
+	}
+	if e.rules[anchor] != first || j.data.Anchors[key].Pending < 0 {
+		t.Fatal("failed load lost installed rules/intent")
+	}
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if !strings.Contains(e.rules[anchor], "rdr-to") || len(j.data.Anchors[key].History) != count+1 {
+		t.Fatal("endpoint install did not retire prior owner")
+	}
+	p.OnServiceDelete(svc)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if strings.TrimSpace(e.rules[anchor]) != "" || len(j.data.Anchors[key].History) != count+2 {
+		t.Fatal("deletion lost ownership history")
+	}
+	replacement := svc.DeepCopy()
+	replacement.UID = "uid2"
+	p.OnServiceAdd(replacement)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	r := j.data.Anchors[key]
+	if r.History[r.Active].UID != "uid2" || len(r.History) != count+3 {
+		t.Fatal("recreated Service adopted prior UID")
+	}
+}
