--- /dev/null
+++ internal/factory/container/oci_cpu_json_test.go
@@ -0,0 +1,56 @@
+//go:build freebsd
+
+package container_test
+
+import (
+	"encoding/json"
+	"reflect"
+	"testing"
+
+	"github.com/cri-o/cri-o/internal/factory/container"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// The exact OCI CPU section CRI-O writes for what the kubelet sends (shares always
+// 2, period 100000; quota 0 for an unlimited container, the CFS quota in
+// microseconds for a limited one) and for the unlimited infra container.  ocijail's
+// unit test (rdom-apply.cpp, "the OCI CPU sections CRI-O generates") feeds the same
+// strings to its parser with the capability on, so a change on either side breaks a
+// test.  A plain test: the Ginkgo specs of SpecSetLinuxContainerResources are skipped
+// on FreeBSD.
+func TestFreeBSDOCICPUSection(t *testing.T) {
+	for _, tc := range []struct {
+		name  string
+		quota int64
+		want  string
+	}{
+		{"kubelet unlimited container", 0, `{"shares":2,"quota":-1,"period":100000}`},
+		{"kubelet limited container", 20000, `{"shares":2,"quota":20000,"period":100000}`},
+		{"infra container", -1, `{"shares":2,"quota":-1,"period":100000}`},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			sut, err := container.New()
+			if err != nil {
+				t.Fatal(err)
+			}
+			r := &types.LinuxContainerResources{CpuPeriod: 100000, CpuShares: 2, CpuQuota: tc.quota}
+			if err := sut.SpecSetLinuxContainerResources(r, 0); err != nil {
+				t.Fatal(err)
+			}
+			got, err := json.Marshal(sut.Spec().Config.Linux.Resources.CPU)
+			if err != nil {
+				t.Fatal(err)
+			}
+			var g, w map[string]any
+			if err := json.Unmarshal(got, &g); err != nil {
+				t.Fatal(err)
+			}
+			if err := json.Unmarshal([]byte(tc.want), &w); err != nil {
+				t.Fatal(err)
+			}
+			if !reflect.DeepEqual(g, w) {
+				t.Fatalf("OCI cpu section %s, want %s", got, tc.want)
+			}
+		})
+	}
+}
