--- pkg/proxy/pf/dual_stack_nodeip_test.go.orig
+++ pkg/proxy/pf/dual_stack_nodeip_test.go
@@ -0,0 +1,56 @@
+package pf
+
+import (
+	"context"
+	"net"
+	"strings"
+	"testing"
+	"time"
+
+	v1 "k8s.io/api/core/v1"
+	discovery "k8s.io/api/discovery/v1"
+	"k8s.io/utils/ptr"
+)
+
+// Exercise the public dual-stack constructor and informer delivery. The PF
+// command runner is fake; no /dev/pf or network traffic is touched.
+func TestDualStackIPv6RulesUseIPv6NodeSource(t *testing.T) {
+	e := &udpPFExec{rules: map[string]string{}}
+	p, err := NewDualStackProxier(context.Background(), e, time.Second, time.Millisecond,
+		map[v1.IPFamily]LocalTrafficDetector{v1.IPv4Protocol: NewDetectLocalByCIDR("10.244.0.0/16"), v1.IPv6Protocol: NewDetectLocalByCIDR("fd00:244::/64")},
+		"worker", map[v1.IPFamily]net.IP{v1.IPv4Protocol: net.ParseIP("192.0.2.1"), v1.IPv6Protocol: net.ParseIP("fd00:100::1")}, nil, nil, nil)
+	if err != nil {
+		t.Fatal(err)
+	}
+	svc := udpTestService()
+	svc.Spec.ClusterIP = "fd00:96::20"
+	svc.Spec.ClusterIPs = []string{svc.Spec.ClusterIP}
+	svc.Spec.IPFamilies = []v1.IPFamily{v1.IPv6Protocol}
+	svc.Spec.Type = v1.ServiceTypeClusterIP
+	svc.Spec.Ports[0].Protocol = v1.ProtocolTCP
+	svc.Spec.Ports[0].NodePort = 0
+	ep := udpTestSlice()
+	ep.AddressType = discovery.AddressTypeIPv6
+	ep.Ports[0].Protocol = ptr.To(v1.ProtocolTCP)
+	ep.Endpoints[0].Addresses = []string{"fd00:244::9"}
+	p.OnServiceAdd(svc)
+	p.OnEndpointSliceAdd(ep)
+	p.OnServiceSynced()
+	p.OnEndpointSlicesSynced()
+	found := false
+	for _, rules := range e.rules {
+		if !strings.Contains(rules, "to fd00:96::20 port 53") {
+			continue
+		}
+		found = true
+		if !strings.Contains(rules, "nat-to fd00:100::1") {
+			t.Fatalf("missing IPv6 node source in rules: %s", rules)
+		}
+		if strings.Contains(rules, "192.0.2.1") {
+			t.Fatalf("IPv4 source leaked into IPv6 rules: %s", rules)
+		}
+	}
+	if !found {
+		t.Fatal("no IPv6 Service rules generated")
+	}
+}
