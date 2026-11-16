--- cmd/kube-proxy/app/server_freebsd_udp_test.go.orig
+++ cmd/kube-proxy/app/server_freebsd_udp_test.go
@@ -0,0 +1,63 @@
+//go:build freebsd
+
+package app
+
+import (
+	"context"
+	"fmt"
+	"net"
+	"reflect"
+	"strings"
+	"testing"
+	"time"
+
+	v1 "k8s.io/api/core/v1"
+	"k8s.io/client-go/tools/events"
+	proxyconfigapi "k8s.io/kubernetes/pkg/proxy/apis/config"
+	"k8s.io/kubernetes/pkg/proxy/healthcheck"
+	"k8s.io/kubernetes/pkg/proxy/pf"
+	"k8s.io/utils/exec"
+)
+
+func TestPFUDPCleanupRequiresNodeCIDRWatchdog(t *testing.T) {
+	t.Setenv("FIVEBSD_PF_UDP_CLEANUP", "observe")
+	s := &ProxyServer{}
+	for _, tc := range []struct {
+		dual bool
+		mode proxyconfigapi.LocalMode
+	}{
+		{false, proxyconfigapi.LocalModeClusterCIDR}, {true, proxyconfigapi.LocalModeNodeCIDR},
+	} {
+		config := &proxyconfigapi.KubeProxyConfiguration{DetectLocalMode: tc.mode}
+		if _, err := s.createProxier(context.Background(), config, tc.dual, false); err == nil || !strings.Contains(err.Error(), "PodCIDR watchdog") {
+			t.Fatalf("unsafe source-scope lifecycle accepted: %v", err)
+		}
+	}
+}
+
+// Exercise the production argument-forwarding branch. The replacement returns
+// before constructing PF, so this test never opens /dev/pf or launches pfctl.
+func TestPFUDPCleanupForwardsActualNodePodCIDRs(t *testing.T) {
+	t.Setenv("FIVEBSD_PF_UDP_CLEANUP", "observe")
+	s := &ProxyServer{NodeName: "worker", PrimaryIPFamily: v1.IPv4Protocol, NodeIPs: map[v1.IPFamily]net.IP{v1.IPv4Protocol: net.ParseIP("192.0.2.7")}, podCIDRs: []string{"10.244.7.0/24"}}
+	config := &proxyconfigapi.KubeProxyConfiguration{DetectLocalMode: proxyconfigapi.LocalModeNodeCIDR}
+	config.DetectLocal.ClusterCIDRs = []string{"10.244.0.0/16"}
+	calls := 0
+	constructor := func(ctx context.Context, family v1.IPFamily, executor exec.Interface, syncPeriod, minSyncPeriod time.Duration, detector pf.LocalTrafficDetector, node string, ip net.IP, recorder events.EventRecorder, health *healthcheck.ProxyHealthServer, addresses []string, cidrs ...string) (*pf.Proxier, error) {
+		calls++
+		if !reflect.DeepEqual(cidrs, s.podCIDRs) || reflect.DeepEqual(cidrs, config.DetectLocal.ClusterCIDRs) {
+			t.Fatalf("actual Node PodCIDRs lost: %v", cidrs)
+		}
+		if family != s.PrimaryIPFamily || node != s.NodeName || !ip.Equal(s.NodeIPs[family]) {
+			t.Fatal("node identity not forwarded")
+		}
+		if !detector.IsImplemented() || !strings.Contains(detector.IfLocal(), s.podCIDRs[0]) {
+			t.Fatalf("detector not scoped to actual node: %s", detector.IfLocal())
+		}
+		return nil, fmt.Errorf("constructor intercepted before PF access")
+	}
+	_, err := s.createProxierWithPFConstructor(context.Background(), config, false, false, constructor)
+	if calls != 1 || err == nil || !strings.Contains(err.Error(), "constructor intercepted before PF access") {
+		t.Fatalf("constructor not reached exactly once: %d %v", calls, err)
+	}
+}
