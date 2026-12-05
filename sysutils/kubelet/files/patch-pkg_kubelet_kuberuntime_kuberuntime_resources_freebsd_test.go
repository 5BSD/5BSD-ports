--- /dev/null
+++ pkg/kubelet/kuberuntime/kuberuntime_resources_freebsd_test.go
@@ -0,0 +1,40 @@
+package kuberuntime
+
+import (
+	"context"
+	v1 "k8s.io/api/core/v1"
+	"k8s.io/apimachinery/pkg/api/resource"
+	"testing"
+)
+
+func Test5BSDMemoryResourceTransport(t *testing.T) {
+	for _, tc := range []struct {
+		name, limit, request string
+		want                 int64
+	}{
+		{"binary units", "64Mi", "8Mi", 67108864},
+		{"decimal units", "64M", "8M", 64000000},
+		{"fractional binary", "1.5Mi", "", 1572864},
+		{"request is not a limit", "", "64Mi", 0},
+		{"unlimited", "", "", 0},
+		{"large limit", "8Gi", "", 8589934592},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			c := &v1.Container{Resources: v1.ResourceRequirements{Limits: v1.ResourceList{}, Requests: v1.ResourceList{}}}
+			if tc.limit != "" {
+				c.Resources.Limits[v1.ResourceMemory] = resource.MustParse(tc.limit)
+			}
+			if tc.request != "" {
+				c.Resources.Requests[v1.ResourceMemory] = resource.MustParse(tc.request)
+			}
+			if got := freeBSDContainerResources(c).MemoryLimitInBytes; got != tc.want {
+				t.Fatalf("create bytes %d, want %d", got, tc.want)
+			}
+			m := &kubeGenericRuntimeManager{}
+			got := m.generateContainerResources(context.Background(), &v1.Pod{}, c)
+			if got.Linux == nil || got.Linux.MemoryLimitInBytes != tc.want {
+				t.Fatalf("update resources %v", got)
+			}
+		})
+	}
+}
