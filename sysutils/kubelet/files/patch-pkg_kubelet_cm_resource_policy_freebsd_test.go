--- /dev/null
+++ pkg/kubelet/cm/resource_policy_freebsd_test.go
@@ -0,0 +1,50 @@
+//go:build freebsd
+
+package cm
+
+import (
+	"context"
+	"k8s.io/utils/cpuset"
+	"strings"
+	"testing"
+)
+
+func TestFreeBSDResourcePolicies(t *testing.T) {
+	for _, tc := range []struct {
+		name   string
+		config NodeConfig
+		want   string
+	}{
+		{"empty", NodeConfig{}, ""},
+		{"defaults", NodeConfig{CPUManagerPolicy: "none", MemoryManagerPolicy: "None", TopologyManagerPolicy: "none", TopologyManagerScope: "container"}, ""},
+		{"pid default zero", NodeConfig{PodPidsLimit: 0}, ""},
+		{"pid unlimited", NodeConfig{PodPidsLimit: -1}, ""},
+		{"positive pod pid limit", NodeConfig{PodPidsLimit: 32}, "pod PID limits"},
+		{"reserved CPUs", NodeConfig{NodeAllocatableConfig: NodeAllocatableConfig{ReservedSystemCPUs: cpuset.New(0)}}, "reservedSystemCPUs"},
+		{"static", NodeConfig{CPUManagerPolicy: "static"}, "CPU manager"},
+		{"unknown CPU", NodeConfig{CPUManagerPolicy: "None"}, "CPU manager"},
+		{"CPU options", NodeConfig{CPUManagerPolicyOptions: map[string]string{"full-pcpus-only": "true"}}, "CPU manager"},
+		{"topology", NodeConfig{TopologyManagerPolicy: "single-numa-node"}, "topology manager"},
+		{"scope", NodeConfig{TopologyManagerScope: "pod"}, "scope"},
+		{"topology options", NodeConfig{TopologyManagerPolicyOptions: map[string]string{"prefer-closest-numa-nodes": "true"}}, "options"},
+		{"memory", NodeConfig{MemoryManagerPolicy: "Static"}, "memory manager"},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			err := validateFreeBSDResourcePolicies(tc.config)
+			if tc.want == "" {
+				if err != nil {
+					t.Fatal(err)
+				}
+				return
+			}
+			if err == nil || !strings.Contains(err.Error(), tc.want) {
+				t.Fatalf("got %v", err)
+			}
+			// Nil dependencies prove rejection precedes machine-info/device startup.
+			_, err = NewContainerManager(context.Background(), nil, nil, tc.config, false, nil, nil)
+			if err == nil || !strings.Contains(err.Error(), tc.want) {
+				t.Fatalf("constructor: %v", err)
+			}
+		})
+	}
+}
