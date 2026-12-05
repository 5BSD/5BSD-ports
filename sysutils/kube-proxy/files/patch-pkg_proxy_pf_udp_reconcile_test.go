--- pkg/proxy/pf/udp_reconcile_test.go.orig
+++ pkg/proxy/pf/udp_reconcile_test.go
@@ -0,0 +1,448 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"io"
+	"net"
+	"strings"
+	"testing"
+	"time"
+
+	v1 "k8s.io/api/core/v1"
+	discovery "k8s.io/api/discovery/v1"
+	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
+	"k8s.io/apimachinery/pkg/util/sets"
+	utilexec "k8s.io/utils/exec"
+	"k8s.io/utils/ptr"
+)
+
+// These tests execute the complete reconciliation path, with only pfctl and
+// interface discovery replaced. They do not exercise kernel PF state matching.
+type udpPFExec struct {
+	utilexec.Interface
+	rules map[string]string
+	tables map[string]bool
+	calls []string
+	fail  string
+}
+type udpPFCmd struct {
+	utilexec.Cmd
+	exec  *udpPFExec
+	args  []string
+	stdin io.Reader
+}
+
+func (e *udpPFExec) Command(cmd string, args ...string) utilexec.Cmd {
+	if cmd != "pfctl" {
+		panic("unexpected executable: " + cmd)
+	}
+	return &udpPFCmd{exec: e, args: args}
+}
+func (c *udpPFCmd) SetStdin(r io.Reader)            { c.stdin = r }
+func (c *udpPFCmd) CombinedOutput() ([]byte, error) {
+	err := c.Run()
+	if err == nil {
+		return nil, nil
+	}
+	if err.Error() == "table absent" {
+		return []byte("pfctl: Table does not exist"), err
+	}
+	return []byte("pfctl: Operation not permitted"), err
+}
+func (c *udpPFCmd) Run() error {
+	command := strings.Join(c.args, " ")
+	c.exec.calls = append(c.exec.calls, command)
+	if c.exec.fail != "" && strings.Contains(command, c.exec.fail) {
+		c.exec.fail = ""
+		return errors.New("injected PF transaction failure")
+	}
+	if len(c.args) < 4 || c.args[0] != "-a" {
+		panic("unexpected PF command: " + command)
+	}
+	if c.args[2] == "-f" {
+		data, err := io.ReadAll(c.stdin)
+		if err != nil {
+			return err
+		}
+		c.exec.rules[c.args[1]] = string(data)
+		if strings.Contains(string(data), "table <local_sources>") {
+			c.exec.tables[c.args[1]] = true
+		}
+	} else if len(c.args) >= 6 && c.args[2] == "-t" && c.args[4] == "-T" && c.args[5] == "kill" {
+		if !c.exec.tables[c.args[1]] {
+			return errors.New("table absent")
+		}
+		delete(c.exec.tables, c.args[1])
+	} else if c.args[2] == "-F" && c.args[3] == "rules" {
+		delete(c.exec.rules, c.args[1])
+	}
+	return nil
+}
+
+type udpPFNetwork struct{ err error }
+
+func (n *udpPFNetwork) InterfaceAddrs() ([]net.Addr, error) {
+	return []net.Addr{&net.IPNet{IP: net.ParseIP("172.30.55.2"), Mask: net.CIDRMask(24, 32)}}, n.err
+}
+func newUDPTestProxier(t *testing.T) (*Proxier, *udpPFExec, *udpPFNetwork) {
+	t.Helper()
+	e := &udpPFExec{rules: map[string]string{}, tables: map[string]bool{}}
+	p, err := NewProxier(context.Background(), v1.IPv4Protocol, e, time.Second, time.Millisecond,
+		NewDetectLocalByCIDR("10.244.0.0/16"), "worker", net.ParseIP("172.30.55.2"), nil, nil, nil)
+	if err != nil {
+		t.Fatal(err)
+	}
+	n := &udpPFNetwork{}
+	p.networkInterfacer = n
+	p.udpInventory = func(context.Context) (udpPlanInventory, error) {
+		return udpPlanInventory{Complete: true, LocalCreator: 42}, nil
+	}
+	p.udpRemove = func(context.Context, []udpExistingStateID) (int, error) {
+		t.Fatal("unexpected state deletion")
+		return 0, nil
+	}
+	p.setInitialized(true)
+	return p, e, n
+}
+func udpTestService() *v1.Service {
+	return &v1.Service{ObjectMeta: metav1.ObjectMeta{Name: "datagram", Namespace: "test"}, Spec: v1.ServiceSpec{
+		Type: v1.ServiceTypeNodePort, ClusterIP: "10.96.0.20", ClusterIPs: []string{"10.96.0.20"},
+		IPFamilies: []v1.IPFamily{v1.IPv4Protocol}, ExternalTrafficPolicy: v1.ServiceExternalTrafficPolicyCluster,
+		Ports: []v1.ServicePort{{Name: "udp", Protocol: v1.ProtocolUDP, Port: 53, NodePort: 30053}},
+	}}
+}
+func udpTestSlice() *discovery.EndpointSlice {
+	return &discovery.EndpointSlice{ObjectMeta: metav1.ObjectMeta{Name: "datagram-1", Namespace: "test",
+		Labels: map[string]string{discovery.LabelServiceName: "datagram"}}, AddressType: discovery.AddressTypeIPv4,
+		Ports: []discovery.EndpointPort{{Name: ptr.To("udp"), Protocol: ptr.To(v1.ProtocolUDP), Port: ptr.To(int32(5353))}},
+		Endpoints: []discovery.Endpoint{{Addresses: []string{"10.244.1.9"}, NodeName: ptr.To("worker"),
+			Conditions: discovery.EndpointConditions{Ready: ptr.To(true)}}},
+	}
+}
+func udpServiceAnchor(p *Proxier, protocol v1.Protocol) string {
+	for _, svc := range p.svcPortMap {
+		if svc.Protocol() == protocol {
+			return "cni-rdr/" + svc.(*servicePortInfo).anchorName
+		}
+	}
+	panic("missing service")
+}
+func requireUDPDrops(t *testing.T, rules string) {
+	t.Helper()
+	for _, direction := range []string{"in", "out"} {
+		for _, destination := range []string{"10.96.0.20 port 53", "172.30.55.2 port 30053"} {
+			expected := "block drop " + direction + " quick inet proto udp from any to " + destination
+			if !strings.Contains(rules, expected) {
+				t.Fatalf("missing %q in %s", expected, rules)
+			}
+		}
+	}
+	if strings.Contains(rules, "rdr-to") || strings.Contains(rules, "nat-to") {
+		t.Fatalf("empty pool translates: %s", rules)
+	}
+}
+func TestUDPReconcileEndpointLifecycle(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	svc := udpTestService()
+	p.OnServiceAdd(svc)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+	requireUDPDrops(t, e.rules[anchor])
+	ep := udpTestSlice()
+	for _, phase := range []string{"add", "remove", "restore"} {
+		if phase == "remove" {
+			p.OnEndpointSliceDelete(ep)
+		} else {
+			p.OnEndpointSliceAdd(ep)
+		}
+		if err := p.syncProxyRules(); err != nil {
+			t.Fatal(err)
+		}
+		rules := e.rules[anchor]
+		if phase == "remove" {
+			requireUDPDrops(t, rules)
+			continue
+		}
+		if !strings.Contains(rules, "proto udp from any to 10.96.0.20 port 53 rdr-to { 10.244.1.9 } port 5353") {
+			t.Fatalf("%s missing UDP endpoint: %s", phase, rules)
+		}
+		if strings.Contains(rules, "proto tcp") || strings.Contains(rules, "block drop") {
+			t.Fatalf("%s incorrect rules: %s", phase, rules)
+		}
+	}
+}
+func TestUDPReconcileDeleteRetry(t *testing.T) {
+	for _, operation := range []string{"-F Tables", "-F rules"} {
+		t.Run(operation, func(t *testing.T) {
+			p, e, _ := newUDPTestProxier(t)
+			svc := udpTestService()
+			p.OnServiceAdd(svc)
+			if err := p.syncProxyRules(); err != nil {
+				t.Fatal(err)
+			}
+			anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+			p.OnServiceDelete(svc)
+			e.fail = operation
+			if err := p.syncProxyRules(); err == nil {
+				t.Fatal("cleanup failure reported success")
+			}
+			if len(p.svcPortMap) != 0 || p.pendingStaleAnchors.Len() != 1 {
+				t.Fatal("consumed deletion was not retained")
+			}
+			if err := p.syncProxyRules(); err != nil {
+				t.Fatal(err)
+			}
+			if _, ok := e.rules[anchor]; ok {
+				t.Fatal("retry did not remove rules")
+			}
+			if p.pendingStaleAnchors.Len() != 0 {
+				t.Fatal("successful deletion remains pending")
+			}
+			calls := len(e.calls)
+			if err := p.syncProxyRules(); err != nil {
+				t.Fatal(err)
+			}
+			if len(e.calls) != calls {
+				t.Fatal("deleted anchor retried forever")
+			}
+		})
+	}
+}
+func TestUDPReconcileRecreatedServiceCancelsDeletion(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	svc := udpTestService()
+	p.OnServiceAdd(svc)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+	p.OnServiceDelete(svc)
+	e.fail = "-F rules"
+	if err := p.syncProxyRules(); err == nil {
+		t.Fatal("expected failure")
+	}
+	p.OnServiceAdd(svc)
+	e.calls = nil
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	requireUDPDrops(t, e.rules[anchor])
+	for _, call := range e.calls {
+		if strings.Contains(call, "-F ") {
+			t.Fatalf("recreated service flushed: %s", call)
+		}
+	}
+	if p.pendingStaleAnchors.Len() != 0 {
+		t.Fatal("recreated anchor remains pending")
+	}
+}
+func TestUDPReconcileLoadFailureAndRetry(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	p.OnEndpointSliceAdd(udpTestSlice())
+	e.fail = "-f -"
+	if err := p.syncProxyRules(); err == nil {
+		t.Fatal("load failure reported success")
+	}
+	if len(e.rules) != 0 {
+		t.Fatal("failed load published rules")
+	}
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if !strings.Contains(e.rules[udpServiceAnchor(p, v1.ProtocolUDP)], "rdr-to") {
+		t.Fatal("load not retried")
+	}
+}
+func TestUDPReconcileAddressFailurePreservesDeletion(t *testing.T) {
+	p, e, n := newUDPTestProxier(t)
+	svc := udpTestService()
+	p.OnServiceAdd(svc)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	p.OnServiceDelete(svc)
+	n.err = errors.New("injected interface failure")
+	calls := len(e.calls)
+	if err := p.syncProxyRules(); err == nil {
+		t.Fatal("address failure reported success")
+	}
+	if len(e.calls) != calls {
+		t.Fatal("changed PF using incomplete node addresses")
+	}
+	n.err = nil
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if len(e.rules) != 0 || p.pendingStaleAnchors.Len() != 0 {
+		t.Fatal("deletion lost across address failure")
+	}
+}
+func TestUDPReconcileProtocolIsolation(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	svc := udpTestService()
+	svc.Spec.Ports = append(svc.Spec.Ports, v1.ServicePort{Name: "tcp", Protocol: v1.ProtocolTCP, Port: 53, NodePort: 30053})
+	p.OnServiceAdd(svc)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	udp, tcp := udpServiceAnchor(p, v1.ProtocolUDP), udpServiceAnchor(p, v1.ProtocolTCP)
+	if udp == tcp {
+		t.Fatal("protocols share anchor")
+	}
+	tcpRules := e.rules[tcp]
+	if strings.Contains(tcpRules, "proto udp") || !strings.Contains(tcpRules, "proto tcp") {
+		t.Fatal("TCP protocol rule mismatch")
+	}
+	updated := svc.DeepCopy()
+	updated.Spec.Ports = updated.Spec.Ports[1:]
+	p.OnServiceUpdate(svc, updated)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if _, ok := e.rules[udp]; ok {
+		t.Fatal("UDP deletion left rules")
+	}
+	if e.rules[tcp] != tcpRules {
+		t.Fatal("UDP deletion changed TCP policy")
+	}
+	// Also check the identical ServicePortName case: protocol is part of the hash.
+	if anchorName("test/datagram:port", "udp", v1.IPv4Protocol) == anchorName("test/datagram:port", "tcp", v1.IPv4Protocol) {
+		t.Fatal("protocol omitted from anchor hash")
+	}
+}
+
+func TestUDPReconcilePolicyTableFailureAndRetry(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	e.fail = "-T kill"
+	if err := p.syncProxyRules(); err == nil {
+		t.Fatal("policy-table cleanup failure reported success")
+	}
+	requireUDPDrops(t, e.rules[udpServiceAnchor(p, v1.ProtocolUDP)])
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	requireUDPDrops(t, e.rules[udpServiceAnchor(p, v1.ProtocolUDP)])
+}
+
+func TestUDPReconcileClusterPolicyMissingLocalSourcesTable(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatalf("missing local_sources table is an idempotent absence: %v", err)
+	}
+	if e.tables[udpServiceAnchor(p, v1.ProtocolUDP)] {
+		t.Fatal("Cluster policy unexpectedly created local_sources")
+	}
+}
+
+func TestUDPReconcileLocalToClusterRemovesLocalSourcesTable(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	local := udpTestService()
+	local.Spec.ExternalTrafficPolicy = v1.ServiceExternalTrafficPolicyLocal
+	p.OnServiceAdd(local)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+	if !e.tables[anchor] {
+		t.Fatal("Local policy did not create local_sources fixture")
+	}
+	cluster := local.DeepCopy()
+	cluster.Spec.ExternalTrafficPolicy = v1.ServiceExternalTrafficPolicyCluster
+	p.OnServiceUpdate(local, cluster)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if e.tables[anchor] {
+		t.Fatal("Cluster policy left stale local_sources table")
+	}
+}
+
+func TestUDPReconcileEndpointEligibility(t *testing.T) {
+	for _, tc := range []struct {
+		name                               string
+		serving, terminating, wantFallback bool
+	}{
+		{name: "unready"},
+		{name: "terminating-not-serving", terminating: true},
+		{name: "serving-terminating-fallback", serving: true, terminating: true, wantFallback: true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			p, e, _ := newUDPTestProxier(t)
+			p.OnServiceAdd(udpTestService())
+			ep := udpTestSlice()
+			ep.Endpoints[0].Conditions = discovery.EndpointConditions{Ready: ptr.To(false), Serving: ptr.To(tc.serving), Terminating: ptr.To(tc.terminating)}
+			p.OnEndpointSliceAdd(ep)
+			if err := p.syncProxyRules(); err != nil {
+				t.Fatal(err)
+			}
+			rules := e.rules[udpServiceAnchor(p, v1.ProtocolUDP)]
+			if !tc.wantFallback {
+				requireUDPDrops(t, rules)
+				return
+			}
+			if !strings.Contains(rules, "rdr-to { 10.244.1.9 } port 5353") || strings.Contains(rules, "block drop") {
+				t.Fatalf("serving-terminating fallback lost: %s", rules)
+			}
+		})
+	}
+}
+
+func TestUDPReconcileRemoteOnlyLocalPolicy(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	svc := udpTestService()
+	svc.Spec.InternalTrafficPolicy = ptr.To(v1.ServiceInternalTrafficPolicyLocal)
+	svc.Spec.ExternalTrafficPolicy = v1.ServiceExternalTrafficPolicyLocal
+	p.OnServiceAdd(svc)
+	ep := udpTestSlice()
+	ep.Endpoints[0].NodeName = ptr.To("remote-worker")
+	p.OnEndpointSliceAdd(ep)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	rules := e.rules[udpServiceAnchor(p, v1.ProtocolUDP)]
+	for _, direction := range []string{"in", "out"} {
+		for _, suffix := range []string{"from any to 10.96.0.20 port 53", "from ! <local_sources> to 172.30.55.2 port 30053"} {
+			expected := "block drop " + direction + " quick inet proto udp " + suffix
+			if !strings.Contains(rules, expected) {
+				t.Fatalf("missing %q: %s", expected, rules)
+			}
+		}
+	}
+	// Kubernetes still allows Pod/node-originated NodePort traffic to use the
+	// cluster pool with external Local policy. Do not turn that into a drop.
+	if !strings.Contains(rules, "proto udp from <local_sources> to 172.30.55.2 port 30053 rdr-to { 10.244.1.9 } port 5353") {
+		t.Fatalf("Pod/node NodePort shortcut lost: %s", rules)
+	}
+	if strings.Contains(rules, "from self to 10.96.0.20") {
+		t.Fatal("node bypasses internal Local policy")
+	}
+}
+
+func TestUDPReconcileAlreadyAbsentAnchor(t *testing.T) {
+	p, e, _ := newUDPTestProxier(t)
+	// Model an anchor removed externally after a failed cleanup. Absent tables
+	// and rules are idempotent success, not an injected PF transaction failure.
+	p.pendingStaleAnchors = sets.NewString(anchorName("test/datagram:udp", "udp", v1.IPv4Protocol))
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if p.pendingStaleAnchors.Len() != 0 || len(e.rules) != 0 {
+		t.Fatal("absent anchor remained pending")
+	}
+	if len(e.calls) != 2 {
+		t.Fatalf("expected table/rule cleanup, got %v", e.calls)
+	}
+	calls := len(e.calls)
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if len(e.calls) != calls {
+		t.Fatal("absent anchor retried forever")
+	}
+}
