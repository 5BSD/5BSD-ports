--- pkg/kubelet/cm/resource_policy_freebsd_test.go.orig
+++ pkg/kubelet/cm/resource_policy_freebsd_test.go
@@ -0,0 +1,51 @@
+//go:build freebsd
+
+package cm
+
+import (
+	"context"
+	"strings"
+	"testing"
+
+	"k8s.io/utils/cpuset"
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
+		{"static CPU placement", NodeConfig{CPUManagerPolicy: "static"}, ""},
+		{"reserved CPUs require static", NodeConfig{NodeAllocatableConfig: NodeAllocatableConfig{ReservedSystemCPUs: cpuset.New(0)}}, "reservedSystemCPUs"},
+		{"static reserved CPUs", NodeConfig{CPUManagerPolicy: "static", NodeAllocatableConfig: NodeAllocatableConfig{ReservedSystemCPUs: cpuset.New(0)}}, ""},
+		{"unknown CPU", NodeConfig{CPUManagerPolicy: "Static"}, "CPU manager"},
+		{"CPU options", NodeConfig{CPUManagerPolicy: "static", CPUManagerPolicyOptions: map[string]string{"full-pcpus-only": "true"}}, "CPU manager policy options"},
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
+			_, err = NewContainerManager(context.Background(), nil, nil, tc.config, false, nil, nil)
+			if err == nil || !strings.Contains(err.Error(), tc.want) {
+				t.Fatalf("constructor: %v", err)
+			}
+		})
+	}
+}
