--- /dev/null
+++ server/nri_resource_freebsd_test.go
@@ -0,0 +1,76 @@
+package server
+
+import (
+	nriapi "github.com/containerd/nri/pkg/api"
+	"strings"
+	"testing"
+)
+
+func TestValidateFreeBSDNRIResources(t *testing.T) {
+	limit := &nriapi.OptionalInt64{Value: 64}
+	swap := &nriapi.OptionalInt64{Value: -1}
+	shares := &nriapi.OptionalUInt64{Value: 1024}
+	quota := &nriapi.OptionalInt64{Value: 1000}
+	period := &nriapi.OptionalUInt64{Value: 50000}
+	cases := []struct {
+		name string
+		r    *nriapi.LinuxResources
+		want string
+	}{
+		{name: "absent"},
+		{name: "empty", r: &nriapi.LinuxResources{}},
+		{name: "CPU affinity", r: &nriapi.LinuxResources{Cpu: &nriapi.LinuxCPU{Cpus: "0-1"}}},
+		{name: "neutral CPU tuple", r: &nriapi.LinuxResources{Cpu: &nriapi.LinuxCPU{Shares: &nriapi.OptionalUInt64{Value: 2}, Quota: &nriapi.OptionalInt64{Value: -1}, Period: &nriapi.OptionalUInt64{Value: 100000}}}},
+		{name: "memory limit", r: &nriapi.LinuxResources{Memory: &nriapi.LinuxMemory{Limit: limit}}, want: "NRI memory controls"},
+		{name: "swap", r: &nriapi.LinuxResources{Memory: &nriapi.LinuxMemory{Swap: swap}}, want: "NRI memory controls"},
+		{name: "CPU weight", r: &nriapi.LinuxResources{Cpu: &nriapi.LinuxCPU{Shares: shares}}, want: "CPU weight"},
+		{name: "CPU quota", r: &nriapi.LinuxResources{Cpu: &nriapi.LinuxCPU{Quota: quota}}, want: "CPU quota"},
+		{name: "CPU period", r: &nriapi.LinuxResources{Cpu: &nriapi.LinuxCPU{Period: period}}, want: "CPU period"},
+		{name: "NUMA affinity", r: &nriapi.LinuxResources{Cpu: &nriapi.LinuxCPU{Mems: "0"}}, want: "NUMA memory-node affinity"},
+		{name: "PIDs", r: &nriapi.LinuxResources{Pids: &nriapi.LinuxPids{Limit: 128}}, want: "PID limits"},
+		{name: "zero PID limit omitted by OCI conversion", r: &nriapi.LinuxResources{Pids: &nriapi.LinuxPids{Limit: 0}}, want: "PID limits"},
+		{name: "block I/O class", r: &nriapi.LinuxResources{BlockioClass: &nriapi.OptionalString{Value: "class"}}, want: "container resource controls"},
+		{name: "RDT class", r: &nriapi.LinuxResources{RdtClass: &nriapi.OptionalString{Value: "class"}}, want: "container resource controls"},
+		{name: "hugepages", r: &nriapi.LinuxResources{HugepageLimits: []*nriapi.HugepageLimit{{PageSize: "2MB", Limit: 1}}}, want: "container resource controls"},
+		{name: "unified", r: &nriapi.LinuxResources{Unified: map[string]string{"memory.max": "64"}}, want: "container resource controls"},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			err := validateFreeBSDNRIResources(tc.r)
+			if tc.want == "" && err != nil {
+				t.Fatalf("unexpected error: %v", err)
+			}
+			if tc.want != "" && (err == nil || !strings.Contains(err.Error(), tc.want)) {
+				t.Fatalf("error=%v, want substring %q", err, tc.want)
+			}
+		})
+	}
+}
+
+func TestValidateFreeBSDNRIAdjustment(t *testing.T) {
+	zero := &nriapi.OptionalInt{Value: 0}
+	nonzero := &nriapi.OptionalInt{Value: 100}
+	cases := []struct {
+		name string
+		a    *nriapi.ContainerAdjustment
+		want string
+	}{
+		{name: "absent"},
+		{name: "zero OOM adjustment", a: &nriapi.ContainerAdjustment{Linux: &nriapi.LinuxContainerAdjustment{OomScoreAdj: zero}}},
+		{name: "CPU affinity", a: &nriapi.ContainerAdjustment{Linux: &nriapi.LinuxContainerAdjustment{Resources: &nriapi.LinuxResources{Cpu: &nriapi.LinuxCPU{Cpus: "0-1"}}}}},
+		{name: "OOM adjustment", a: &nriapi.ContainerAdjustment{Linux: &nriapi.LinuxContainerAdjustment{OomScoreAdj: nonzero}}, want: "OOM-score"},
+		{name: "cgroup path", a: &nriapi.ContainerAdjustment{Linux: &nriapi.LinuxContainerAdjustment{CgroupsPath: "/custom"}}, want: "cgroup paths"},
+		{name: "devices", a: &nriapi.ContainerAdjustment{Linux: &nriapi.LinuxContainerAdjustment{Devices: []*nriapi.LinuxDevice{{}}}}, want: "device mappings"},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			err := validateFreeBSDNRIAdjustment(tc.a)
+			if tc.want == "" && err != nil {
+				t.Fatalf("unexpected error: %v", err)
+			}
+			if tc.want != "" && (err == nil || !strings.Contains(err.Error(), tc.want)) {
+				t.Fatalf("error=%v, want substring %q", err, tc.want)
+			}
+		})
+	}
+}
