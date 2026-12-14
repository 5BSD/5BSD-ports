--- /dev/null
+++ server/resource_cpu_freebsd_test.go
@@ -0,0 +1,135 @@
+package server
+
+import (
+	"strings"
+	"testing"
+
+	"github.com/cri-o/cri-o/internal/oci"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+var (
+	capsQuotaOn  = oci.RDOMCaps{CPUQuota: true}
+	capsQuotaOff = oci.RDOMCaps{}
+)
+
+// The strict and the capable form of the one rule: a finite quota is accepted
+// only when the runtime enforces it; everything else is rejected as before.
+func TestFreeBSDCPUBandwidthRule(t *testing.T) {
+	for _, tc := range []struct {
+		name          string
+		quota, period int64
+		caps          oci.RDOMCaps
+		creating      bool
+		want          string // "" accepted, else a substring of the error
+	}{
+		{"neutral defaults, no capability", -1, 100000, capsQuotaOff, true, ""},
+		{"unset, no capability", 0, 0, capsQuotaOff, true, ""},
+		{"finite quota, no capability", 50000, 100000, capsQuotaOff, true, "quota enforcement is unsupported"},
+		{"finite quota, no capability, update", 50000, 100000, capsQuotaOff, false, "quota enforcement is unsupported"},
+		{"odd period, no capability", 0, 50000, capsQuotaOff, true, "period enforcement is unsupported"},
+		{"below -1", -2, 100000, capsQuotaOn, true, "invalid FreeBSD CPU quota"},
+		{"finite quota", 50000, 100000, capsQuotaOn, true, ""},
+		{"finite quota, other period", 20000, 50000, capsQuotaOn, true, ""},
+		{"minimum quota and period", 1000, 1000, capsQuotaOn, true, ""},
+		{"maximum period", 500000, 1000000, capsQuotaOn, true, ""},
+		{"quota below the minimum", 999, 100000, capsQuotaOn, true, "minimum 1000"},
+		{"period below the minimum", 5000, 999, capsQuotaOn, true, "invalid FreeBSD CPU period"},
+		{"period above the maximum", 5000, 1000001, capsQuotaOn, true, "invalid FreeBSD CPU period"},
+		{"negative period", 0, -1, capsQuotaOn, true, "invalid FreeBSD CPU period"},
+		{"create: finite quota without a period", 50000, 0, capsQuotaOn, true, "explicit CPU period"},
+		{"update: quota alone applies to the live period", 50000, 0, capsQuotaOn, false, ""},
+		{"update: period alone applies to the live quota", 0, 20000, capsQuotaOn, false, ""},
+		{"update: unlimited", -1, 0, capsQuotaOn, false, ""},
+		{"unlimited with a period", -1, 50000, capsQuotaOn, true, ""},
+		{"period alone", 0, 50000, capsQuotaOn, true, ""},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			err := validateFreeBSDCPUBandwidth(tc.quota, tc.period, tc.caps, tc.creating)
+			switch {
+			case tc.want == "" && err != nil:
+				t.Fatalf("rejected: %v", err)
+			case tc.want != "" && (err == nil || !strings.Contains(err.Error(), tc.want)):
+				t.Fatalf("error %v, want %q", err, tc.want)
+			}
+		})
+	}
+}
+
+func TestFreeBSDCreateWithCapabilityKeepsTheOtherGates(t *testing.T) {
+	// The strict form is the form without capability: unchanged.
+	if err := validatePlatformResourceCreate(&types.LinuxContainerResources{CpuQuota: 50000, CpuPeriod: 100000}); err == nil {
+		t.Fatal("the strict form accepted a CPU quota")
+	}
+	ok := &types.LinuxContainerResources{CpuShares: 2, CpuQuota: 50000, CpuPeriod: 100000}
+	if err := validatePlatformResourceCreateWith(ok, capsQuotaOn); err != nil {
+		t.Fatalf("a quota with the capability: %v", err)
+	}
+	if err := validatePlatformResourceCreateWith(ok, capsQuotaOff); err == nil {
+		t.Fatal("a quota without the capability")
+	}
+	// Weight, memory, swap, OOM score and NUMA stay rejected with the capability.
+	for name, r := range map[string]*types.LinuxContainerResources{
+		"weight":      {CpuShares: 102, CpuQuota: 50000, CpuPeriod: 100000},
+		"memory":      {MemoryLimitInBytes: 64 << 20},
+		"swap":        {MemorySwapLimitInBytes: 64 << 20},
+		"oom":         {OomScoreAdj: 100},
+		"numa":        {CpusetMems: "0"},
+		"shares of 1": {CpuShares: 1},
+	} {
+		if err := validatePlatformResourceCreateWith(r, capsQuotaOn); err == nil {
+			t.Fatalf("%s accepted with the quota capability", name)
+		}
+	}
+	// CRI zero quota is unset (the zero-quota patch maps it to -1 later).
+	if err := validatePlatformResourceCreateWith(&types.LinuxContainerResources{CpuShares: 2, CpuPeriod: 100000}, capsQuotaOn); err != nil {
+		t.Fatalf("kubelet's unlimited container: %v", err)
+	}
+}
+
+func TestFreeBSDUpdateWithCapability(t *testing.T) {
+	q := &types.LinuxContainerResources{CpuQuota: 20000, CpuPeriod: 50000}
+	if err := validatePlatformResourceUpdate(q, nil); err == nil {
+		t.Fatal("the strict form accepted a CPU quota update")
+	}
+	if err := validatePlatformResourceUpdateWith(q, nil, capsQuotaOn); err != nil {
+		t.Fatalf("quota update with the capability: %v", err)
+	}
+	if err := validatePlatformResourceUpdateWith(q, nil, capsQuotaOff); err == nil {
+		t.Fatal("quota update without the capability")
+	}
+	for name, r := range map[string]*types.LinuxContainerResources{
+		"memory":   {MemoryLimitInBytes: 64 << 20},
+		"weight":   {CpuShares: 1024},
+		"numa":     {CpusetMems: "0"},
+		"hugepage": {HugepageLimits: []*types.HugepageLimit{{PageSize: "2MB", Limit: 1}}},
+		"low":      {CpuQuota: 999},
+	} {
+		if err := validatePlatformResourceUpdateWith(r, nil, capsQuotaOn); err == nil {
+			t.Fatalf("%s update accepted with the quota capability", name)
+		}
+	}
+	if err := validatePlatformResourceUpdateWith(&types.LinuxContainerResources{}, &types.WindowsContainerResources{}, capsQuotaOn); err == nil {
+		t.Fatal("a Windows update accepted")
+	}
+}
+
+// E5-1 applies no pod quota (design 3.3): the pod aggregate stays strict, so a
+// non-zero sandbox quota is a loud error, never accepted and dropped.
+func TestFreeBSDPodQuotaStaysRejectedInE51(t *testing.T) {
+	for _, r := range []*types.LinuxContainerResources{
+		{CpuQuota: 50000, CpuPeriod: 100000},
+		{CpuQuota: 50000},
+	} {
+		if _, err := freeBSDPodCPU(r, nil); err == nil {
+			t.Fatalf("pod quota %+v accepted", r)
+		}
+		if err := validatePlatformPodResourceInputs(r, nil); err == nil {
+			t.Fatalf("pod update quota %+v accepted", r)
+		}
+	}
+	got, err := freeBSDPodCPU(&types.LinuxContainerResources{CpuShares: 2, CpuQuota: -1, CpuPeriod: 100000}, nil)
+	if err != nil || got.CpuQuota != -1 {
+		t.Fatalf("neutral pod aggregate: %+v %v", got, err)
+	}
+}
