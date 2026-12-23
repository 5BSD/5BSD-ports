--- /dev/null
+++ internal/oci/rdom_caps_freebsd_test.go
@@ -0,0 +1,115 @@
+package oci
+
+import (
+	"context"
+	"errors"
+	"testing"
+
+	"github.com/cri-o/cri-o/pkg/config"
+)
+
+func rdomCapsFeatures(enforce []string, kernel *uint64) RDOMFeatures {
+	return RDOMFeatures{Version: 1, Enforce: enforce, KernelFeatures: kernel}
+}
+
+func rdomCapsU64(v uint64) *uint64 { return &v }
+
+// Per-bit gating: the CPU quota needs the runtime to list it and the kernel to
+// have RDOM_CAP_CPU_BANDWIDTH; nothing else enables it.
+func Test5BSDRDOMCapsMatrix(t *testing.T) {
+	for _, tc := range []struct {
+		name    string
+		f       RDOMFeatures
+		present bool
+		want    bool
+	}{
+		{"runtime lists it, kernel has the bit", rdomCapsFeatures([]string{"cpu.quota"}, rdomCapsU64(0x1)), true, true},
+		{"all kernel bits", rdomCapsFeatures([]string{"cpu.quota", "memory.limit"}, rdomCapsU64(0xf)), true, true},
+		{"runtime lists it, kernel lacks the bit", rdomCapsFeatures([]string{"cpu.quota"}, rdomCapsU64(0x4)), true, false},
+		{"runtime lists it, kernel has no rdom", rdomCapsFeatures([]string{"cpu.quota"}, nil), true, false},
+		{"kernel has the bit, runtime lists nothing", rdomCapsFeatures(nil, rdomCapsU64(0x1)), true, false},
+		{"memory is not the quota", rdomCapsFeatures([]string{"memory.limit"}, rdomCapsU64(0x5)), true, false},
+		{"weight bit alone", rdomCapsFeatures([]string{"cpu.quota"}, rdomCapsU64(0x2)), true, false},
+		{"old runtime without the key", RDOMFeatures{}, false, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			if got := capsFromRDOMFeatures(tc.f, tc.present).CPUQuota; got != tc.want {
+				t.Fatalf("CPUQuota=%v, want %v", got, tc.want)
+			}
+		})
+	}
+}
+
+func TestRDOMCapsForPathProbesOnceAndDoesNotCacheFailure(t *testing.T) {
+	old := probeRDOM
+	defer func() { probeRDOM = old }()
+	rdomCapsMu.Lock()
+	rdomCapsByPath = map[string]RDOMCaps{}
+	rdomCapsMu.Unlock()
+
+	calls := 0
+	fail := true
+	probeRDOM = func(_ context.Context, _ string) (RDOMFeatures, bool, error) {
+		calls++
+		if fail {
+			return RDOMFeatures{}, false, errors.New("exec failed")
+		}
+		return rdomCapsFeatures([]string{"cpu.quota"}, rdomCapsU64(0x1)), true, nil
+	}
+	ctx := context.Background()
+	// A failed probe: no capability, and asked again next time.
+	if rdomCapsForPath(ctx, "/x/ocijail").CPUQuota {
+		t.Fatal("a failed probe enabled the quota")
+	}
+	if rdomCapsForPath(ctx, "/x/ocijail").CPUQuota || calls != 2 {
+		t.Fatalf("failure cached or answered true: calls=%d", calls)
+	}
+	fail = false
+	if !rdomCapsForPath(ctx, "/x/ocijail").CPUQuota || calls != 3 {
+		t.Fatalf("probe after recovery: calls=%d", calls)
+	}
+	// Cached from here on, per path.
+	if !rdomCapsForPath(ctx, "/x/ocijail").CPUQuota || calls != 3 {
+		t.Fatalf("not cached: calls=%d", calls)
+	}
+	if !rdomCapsForPath(ctx, "/y/ocijail").CPUQuota || calls != 4 {
+		t.Fatalf("a second runtime was not probed: calls=%d", calls)
+	}
+}
+
+func TestRuntimeRDOMCapsUnknownOrEmptyHandler(t *testing.T) {
+	old := probeRDOM
+	defer func() { probeRDOM = old }()
+	probeRDOM = func(context.Context, string) (RDOMFeatures, bool, error) {
+		t.Fatal("probed a runtime that does not exist")
+		return RDOMFeatures{}, false, nil
+	}
+	r := &Runtime{config: &config.Config{}}
+	if r.RDOMCaps(context.Background(), "").CPUQuota {
+		t.Fatal("no default handler enabled the quota")
+	}
+	if r.RDOMCaps(context.Background(), "unknown").CPUQuota {
+		t.Fatal("an unknown handler enabled the quota")
+	}
+}
+
+func Test5BSDRDOMMemoryCapMatrix(t *testing.T) {
+	for _, tc := range []struct {
+		name string
+		f RDOMFeatures
+		present bool
+		want bool
+	}{
+		{"runtime and kernel enforce memory", rdomCapsFeatures([]string{"memory.limit"}, rdomCapsU64(0x4)), true, true},
+		{"kernel bit without runtime enforcement", rdomCapsFeatures(nil, rdomCapsU64(0x4)), true, false},
+		{"runtime enforcement without kernel bit", rdomCapsFeatures([]string{"memory.limit"}, rdomCapsU64(0x1)), true, false},
+		{"missing runtime feature", RDOMFeatures{}, false, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			if got := capsFromRDOMFeatures(tc.f, tc.present).MemoryLimit; got != tc.want {
+				t.Fatalf("MemoryLimit=%v, want %v", got, tc.want)
+			}
+		})
+	}
+}
+
