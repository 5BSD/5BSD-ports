--- /dev/null
+++ internal/lib/statsserver/rdom_memory_paths_freebsd_test.go
@@ -0,0 +1,116 @@
+//go:build freebsd && criostats_test
+
+package statsserver
+
+import (
+	"context"
+	"errors"
+	"testing"
+	"time"
+
+	"github.com/cri-o/cri-o/internal/hostport"
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	"github.com/cri-o/cri-o/internal/lib/stats"
+	"github.com/cri-o/cri-o/internal/memorystore"
+	"github.com/cri-o/cri-o/internal/oci"
+	"github.com/cri-o/cri-o/pkg/config"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// E5-3 review 1 M1: both CRI stats paths report the domain's committed bytes
+// and headroom, the pod's own statistics come from the pod domain, and a failed
+// readback withholds the numbers instead of falling back to RSS.  Red before
+// the fix: updateSandbox (ListPodSandboxStats) reported the RSS sample and
+// overwrote updateContainerStats' committed bytes in the cache.
+func TestRDOMMemoryStatsOnBothCRIPaths(t *testing.T) {
+	b := sandbox.NewBuilder()
+	b.SetID("pod")
+	b.SetName("pod")
+	b.SetLogDir("test")
+	b.SetShmPath("test")
+	b.SetCreatedAt(time.Now())
+	b.SetNamespace("")
+	b.SetKubeName("")
+	b.SetMountLabel("")
+	b.SetProcessLabel("")
+	b.SetCgroupParent("")
+	b.SetRuntimeHandler("")
+	b.SetResolvPath("")
+	b.SetHostname("")
+	b.SetPortMappings([]*hostport.PortMapping{})
+	b.SetHostNetwork(false)
+	b.SetUsernsMode("")
+	b.SetPodLinuxOverhead(nil)
+	b.SetPodLinuxResources(nil)
+	b.SetPrivileged(false)
+	b.SetContainers(memorystore.New[*oci.Container]())
+	if err := b.SetCRISandbox(b.ID(), nil, nil, &types.PodSandboxMetadata{}); err != nil {
+		t.Fatal(err)
+	}
+	sb, err := b.GetSandbox()
+	if err != nil {
+		t.Fatal(err)
+	}
+	infra := oci.NewSpoofedContainer("pod", "infra", nil, "pod", time.Now(), "")
+	if err = sb.SetInfraContainer(infra); err != nil {
+		t.Fatal(err)
+	}
+	c := oci.NewSpoofedContainer("child", "child", nil, sb.ID(), time.Now(), "")
+	c.StateNoLock().Status = oci.ContainerStateRunning
+	sb.AddContainer(context.Background(), c)
+	p := &cacheParent{sb: sb}
+	p.cfg.ContainerAttachSocketDir = t.TempDir()
+	p.cfg.DefaultRuntime = "test"
+	p.cfg.Runtimes = config.Runtimes{"test": &config.RuntimeHandler{}}
+	p.runtime, err = oci.New(&p.cfg)
+	if err != nil {
+		t.Fatal(err)
+	}
+	rss := func(ts int64) *stats.CgroupStats {
+		s := &stats.CgroupStats{SystemNano: ts}
+		s.MemoryStats.Usage.Usage = 999 // the RSS sample: must never be reported
+		return s
+	}
+	p.runtime.InstallStatsFixture(c.ID(), &cpuRuntimeFixture{samples: []*stats.CgroupStats{rss(100), rss(200), rss(300), rss(400)}})
+	ss := &StatsServer{ctx: context.Background(), parentServerIface: p, ctrStats: map[string]*types.ContainerStats{}, sboxStats: map[string]*types.PodSandboxStats{}, sboxMetrics: map[string]*SandboxMetrics{}}
+
+	limit := uint64(64 << 20)
+	podLimit := uint64(256 << 20)
+	fail := false
+	old := rdomMemoryStatus
+	defer func() { rdomMemoryStatus = old }()
+	rdomMemoryStatus = func(_ *StatsServer, x *oci.Container) (uint64, *uint64, bool, error) {
+		switch {
+		case x == infra:
+			return 100 << 20, &podLimit, true, nil
+		case fail:
+			return 0, nil, true, errors.New("readback failed")
+		}
+		return 40 << 20, &limit, true, nil
+	}
+	check := func(label string, m *types.MemoryUsage, committed, available uint64) {
+		t.Helper()
+		if m.GetWorkingSetBytes().GetValue() != committed || m.GetUsageBytes().GetValue() != committed ||
+			m.GetAvailableBytes().GetValue() != available {
+			t.Fatalf("%s: %+v", label, m)
+		}
+	}
+	st := ss.updateSandbox(sb)
+	if st == nil || len(st.Linux.Containers) != 1 {
+		t.Fatalf("sandbox stats: %+v", st)
+	}
+	check("pod path, container", st.Linux.Containers[0].Memory, 40<<20, 24<<20)
+	check("pod path, cache", ss.ctrStats[c.ID()].Memory, 40<<20, 24<<20)
+	check("pod path, pod domain", st.Linux.Memory, 100<<20, 156<<20)
+	check("container path", ss.updateContainerStats(c, sb).Memory, 40<<20, 24<<20)
+
+	fail = true
+	for label, m := range map[string]*types.MemoryUsage{
+		"pod path":       ss.updateSandbox(sb).Linux.Containers[0].Memory,
+		"container path": ss.updateContainerStats(c, sb).Memory,
+	} {
+		if m == nil || m.WorkingSetBytes != nil || m.UsageBytes != nil || m.RssBytes != nil || m.AvailableBytes != nil {
+			t.Fatalf("%s: a failed readback must withhold the numbers, got %+v", label, m)
+		}
+	}
+}
