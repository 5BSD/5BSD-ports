--- /dev/null
+++ server/sandbox_network_portmapping_test.go
@@ -0,0 +1,62 @@
+//go:build test
+
+package server
+
+import (
+	"context"
+	"reflect"
+	"runtime"
+	"testing"
+
+	"github.com/cri-o/cri-o/internal/hostport"
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	ocimock "github.com/cri-o/cri-o/test/mocks/ocicni"
+	"github.com/cri-o/ocicni/pkg/ocicni"
+	"go.uber.org/mock/gomock"
+	v1 "k8s.io/api/core/v1"
+)
+
+func TestPodNetworkPortMappings(t *testing.T) {
+	for _, populated := range []bool{false, true} {
+		name := "empty"
+		if populated {
+			name = "tcp-udp-sctp-host-addresses"
+		}
+		t.Run(name, func(t *testing.T) {
+			mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
+			mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
+			mock.EXPECT().GetDefaultNetworkName().Return("test-network")
+			s := &Server{}
+			if err := s.config.SetCNIPlugin(mock); err != nil {
+				t.Fatal(err)
+			}
+			sb := &sandbox.Sandbox{}
+			var want []ocicni.PortMapping
+			if populated {
+				sb.SetPortMappings([]*hostport.PortMapping{
+					{HostPort: 12000, ContainerPort: 80, Protocol: v1.ProtocolTCP},
+					{HostPort: 12001, ContainerPort: 53, Protocol: v1.ProtocolUDP, HostIP: "127.0.0.1"},
+					{HostPort: 12002, ContainerPort: 9000, Protocol: v1.ProtocolSCTP, HostIP: "::1"},
+				})
+				if runtime.GOOS == "freebsd" {
+					want = []ocicni.PortMapping{
+						{HostPort: 12000, ContainerPort: 80, Protocol: "tcp"},
+						{HostPort: 12001, ContainerPort: 53, Protocol: "udp", HostIP: "127.0.0.1"},
+						{HostPort: 12002, ContainerPort: 9000, Protocol: "sctp", HostIP: "::1"},
+					}
+				}
+			}
+			pod, err := s.newPodNetwork(context.Background(), sb)
+			if err != nil {
+				t.Fatal(err)
+			}
+			cfg, ok := pod.RuntimeConfig["test-network"]
+			if !ok || !reflect.DeepEqual(cfg.PortMappings, want) {
+				t.Fatalf("CNI mapping handoff: got %#v, want %#v", cfg.PortMappings, want)
+			}
+			if populated && sb.PortMappings()[1].Protocol != v1.ProtocolUDP {
+				t.Fatal("sandbox mapping mutated")
+			}
+		})
+	}
+}
