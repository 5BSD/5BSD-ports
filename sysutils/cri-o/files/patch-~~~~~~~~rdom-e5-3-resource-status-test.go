--- /dev/null
+++ internal/oci/resource_rdom_readback_freebsd_test.go
@@ -0,0 +1,151 @@
+package oci
+
+import (
+	"context"
+	"errors"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/cri-o/cri-o/pkg/config"
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+func TestParseRDOMResources(t *testing.T) {
+	got, err := parseRDOMResources([]byte(`{"cpu":{"quota_us":25000,"period_us":100000},"memory":{"limit":67108864,"committed":4194304}}`))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if got.CPU.QuotaUS == nil || *got.CPU.QuotaUS != 25000 || got.CPU.PeriodUS == nil || *got.CPU.PeriodUS != 100000 {
+		t.Fatalf("cpu: %+v", got.CPU)
+	}
+	if got.Memory.LimitBytes == nil || *got.Memory.LimitBytes != 67108864 || got.Memory.CommittedBytes == nil || *got.Memory.CommittedBytes != 4194304 {
+		t.Fatalf("memory: %+v", got.Memory)
+	}
+}
+
+func TestParseRDOMResourcesUnlimitedAndMalformed(t *testing.T) {
+	got, err := parseRDOMResources([]byte(`{"cpu":{"quota_us":-1,"period_us":100000},"memory":{"limit":-1}}`))
+	if err != nil || got.CPU.QuotaUS == nil || *got.CPU.QuotaUS != -1 || got.Memory.LimitBytes == nil || *got.Memory.LimitBytes != -1 {
+		t.Fatalf("readback=%+v err=%v", got, err)
+	}
+	for _, data := range [][]byte{[]byte(`{`), []byte(`{} {}`)} {
+		if _, err := parseRDOMResources(data); err == nil {
+			t.Fatalf("accepted malformed readback %q", data)
+		}
+	}
+}
+
+// E5-3 review 1 L7: CRI's 0 is "unset", so the readback's -1 (no limit) is
+// reported as 0, never as a negative limit.  Red before the fix: -1 was copied.
+func TestApplyRDOMReadbackMapsUnlimitedMemoryToUnset(t *testing.T) {
+	for _, tc := range []struct {
+		data string
+		want int64
+	}{
+		{`{"cpu":{"quota_us":-1,"period_us":100000},"memory":{"limit":-1}}`, 0},
+		{`{"cpu":{"quota_us":-1,"period_us":100000},"memory":{"limit":67108864}}`, 67108864},
+		{`{"cpu":{"quota_us":-1,"period_us":100000},"memory":{"limit":0}}`, 0},
+	} {
+		rb, err := parseRDOMResources([]byte(tc.data))
+		if err != nil {
+			t.Fatal(err)
+		}
+		l := &types.LinuxContainerResources{MemoryLimitInBytes: 12345}
+		if err := applyRDOMReadback(l, rb); err != nil {
+			t.Fatal(err)
+		}
+		if l.MemoryLimitInBytes != tc.want || l.CpuQuota != -1 || l.CpuPeriod != 100000 {
+			t.Fatalf("%s: got %+v", tc.data, l)
+		}
+	}
+	rb, _ := parseRDOMResources([]byte(`{"cpu":{"period_us":1000001},"memory":{}}`))
+	if err := applyRDOMReadback(&types.LinuxContainerResources{}, rb); err == nil {
+		t.Fatal("accepted an out-of-range period")
+	}
+	committed, limit, err := memoryStatusFromReadback(rdomResourcesReadback{})
+	if err == nil || committed != 0 || limit != nil {
+		t.Fatal("a readback without committed bytes must be an error")
+	}
+	rb, _ = parseRDOMResources([]byte(`{"memory":{"limit":-1,"committed":4096}}`))
+	if committed, limit, err = memoryStatusFromReadback(rb); err != nil || committed != 4096 || limit != nil {
+		t.Fatalf("unlimited: %d %v %v", committed, limit, err)
+	}
+}
+
+// E5-3 review 1 L7 and M1: the readback names the handler's runtime root and,
+// for a container without a platform runtime path (every ordinary container),
+// the handler's runtime path.  Red before the fix: `resources` ran without
+// --root, and only from c.runtimePath, which is empty for such a container, so
+// neither the status readback nor the memory statistics ran at all.
+func TestRDOMTargetUsesTheHandlersPathAndRoot(t *testing.T) {
+	var cfg config.Config
+	cfg.ContainerAttachSocketDir = t.TempDir()
+	cfg.DefaultRuntime = "ocijail"
+	cfg.Runtimes = config.Runtimes{
+		"ocijail": &config.RuntimeHandler{RuntimePath: "/usr/local/bin/ocijail", RuntimeRoot: "/var/run/ocijail-alt"},
+		"plain":   &config.RuntimeHandler{RuntimePath: "/usr/local/bin/ocijail"},
+	}
+	r, err := New(&cfg)
+	if err != nil {
+		t.Fatal(err)
+	}
+	got := r.rdomTarget(&Container{runtimeHandler: "ocijail"})
+	if got.path != "/usr/local/bin/ocijail" || got.root != "/var/run/ocijail-alt" {
+		t.Fatalf("handler target: %+v", got)
+	}
+	if args := rdomResourcesArgs(got, "ctr"); len(args) != 4 || args[0] != "--root" || args[1] != "/var/run/ocijail-alt" || args[2] != "resources" || args[3] != "ctr" {
+		t.Fatalf("args: %q", args)
+	}
+	got = r.rdomTarget(&Container{runtimeHandler: "plain", runtimePath: "/opt/ocijail"})
+	if got.path != "/opt/ocijail" || got.root != config.DefaultRuntimeRoot {
+		t.Fatalf("platform path, default root: %+v", got)
+	}
+}
+
+// E5-3 review 2 M-B: "enforced" is false only when it is known that memory is
+// not enforced; a probe error or an unresolved runtime is a failed readback, so
+// the stats paths withhold the numbers instead of reporting RSS.  Red on the
+// review-1 code: both cases returned enforced=false with no error (RSS).
+func TestRDOMMemoryStatusNeverFallsBackOnAnUnknown(t *testing.T) {
+	old := probeRDOM
+	defer func() { probeRDOM = old }()
+	probeFails := true
+	probeRDOM = func(_ context.Context, _ string) (RDOMFeatures, bool, error) {
+		if probeFails {
+			return RDOMFeatures{}, false, errors.New("features probe failed")
+		}
+		return RDOMFeatures{}, false, nil // an old runtime: nothing enforced
+	}
+	running := func() *Container {
+		return &Container{state: &ContainerState{State: rspec.State{Status: ContainerStateRunning}}}
+	}
+	dir := t.TempDir()
+	if _, _, enforced, err := running().rdomMemoryStatus(rdomTarget{root: "/var/run/ocijail"}); !enforced || err == nil {
+		t.Fatalf("unresolved runtime: enforced=%v err=%v, want a failed readback", enforced, err)
+	}
+	failing := rdomTarget{path: filepath.Join(dir, "probe-fails"), root: "/var/run/ocijail"}
+	if _, _, enforced, err := running().rdomMemoryStatus(failing); !enforced || err == nil {
+		t.Fatalf("probe error: enforced=%v err=%v, want a failed readback", enforced, err)
+	}
+	probeFails = false
+	oldRuntime := rdomTarget{path: filepath.Join(dir, "old-runtime"), root: "/var/run/ocijail"}
+	if _, _, enforced, err := running().rdomMemoryStatus(oldRuntime); enforced || err != nil {
+		t.Fatalf("known not enforced: enforced=%v err=%v", enforced, err)
+	}
+	// A container whose spec carries a limit is enforced whatever the probe
+	// says; its readback is the runtime's answer.
+	probeFails = true
+	script := filepath.Join(dir, "ocijail")
+	if err := os.WriteFile(script, []byte("#!/bin/sh\necho '{\"memory\":{\"limit\":67108864,\"committed\":4096}}'\n"), 0o700); err != nil {
+		t.Fatal(err)
+	}
+	limit := int64(64 << 20)
+	c := running()
+	c.spec = &rspec.Spec{Linux: &rspec.Linux{Resources: &rspec.LinuxResources{Memory: &rspec.LinuxMemory{Limit: &limit}}}}
+	committed, lim, enforced, err := c.rdomMemoryStatus(rdomTarget{path: script, root: "/var/run/ocijail"})
+	if err != nil || !enforced || committed != 4096 || lim == nil || *lim != 64<<20 {
+		t.Fatalf("limited container: %d %v %v %v", committed, lim, enforced, err)
+	}
+}
