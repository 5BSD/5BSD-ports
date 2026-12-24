--- /dev/null
+++ internal/lib/statsserver/metrics_snapshot_freebsd_test.go
@@ -0,0 +1,195 @@
+//go:build freebsd && criostats_test
+
+package statsserver
+
+import (
+	"context"
+	"encoding/json"
+	"errors"
+	"github.com/cri-o/cri-o/internal/hostport"
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	"github.com/cri-o/cri-o/internal/lib/stats"
+	"github.com/cri-o/cri-o/internal/memorystore"
+	"github.com/cri-o/cri-o/internal/oci"
+	"github.com/cri-o/cri-o/pkg/config"
+	storage "go.podman.io/storage"
+	drivers "go.podman.io/storage/drivers"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"os"
+	"path/filepath"
+	"sync"
+	"sync/atomic"
+	"testing"
+	"time"
+)
+
+type unavailableStore struct{ storage.Store }
+
+func (unavailableStore) GraphDriver() (drivers.Driver, error) {
+	return nil, errors.New("fixture has no storage")
+}
+
+type cacheParent struct {
+	sb      *sandbox.Sandbox
+	cfg     config.Config
+	runtime *oci.Runtime
+}
+
+func (p *cacheParent) Runtime() *oci.Runtime              { return p.runtime }
+func (p *cacheParent) ListSandboxes() []*sandbox.Sandbox  { return []*sandbox.Sandbox{p.sb} }
+func (p *cacheParent) GetSandbox(string) *sandbox.Sandbox { return p.sb }
+func (p *cacheParent) Config() *config.Config             { return &p.cfg }
+func (*cacheParent) Store() storage.Store                 { return unavailableStore{} }
+
+type blockedStartSample struct {
+	oci.RuntimeImpl
+	once             sync.Once
+	entered, release chan struct{}
+	fresh            atomic.Bool
+}
+
+func (f *blockedStartSample) CgroupStats(_ context.Context, _ *oci.Container, _ string) (*stats.CgroupStats, error) {
+	wasFresh := f.fresh.Load()
+	f.once.Do(func() { close(f.entered); <-f.release })
+	v := uint64(0)
+	if wasFresh {
+		v = 123456
+	}
+	s := &stats.CgroupStats{SystemNano: time.Now().UnixNano()}
+	s.MemoryStats.Usage.Usage = v
+	return s, nil
+}
+func TestImmutablePublishedMetrics(t *testing.T) {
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
+	if err = sb.SetInfraContainer(oci.NewSpoofedContainer("pod", "infra", nil, "pod", time.Now(), "")); err != nil {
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
+	f := &blockedStartSample{entered: make(chan struct{}), release: make(chan struct{})}
+	p.runtime.InstallStatsFixture(c.ID(), f)
+	ss := &StatsServer{ctx: context.Background(), parentServerIface: p, collectionPeriod: time.Second, sboxStats: map[string]*types.PodSandboxStats{}, ctrStats: map[string]*types.ContainerStats{}, sboxMetrics: map[string]*SandboxMetrics{}}
+	fixtureDir := t.TempDir()
+	netstatData := filepath.Join(fixtureDir, "netstat.json")
+	writeNetstat := func(value string) {
+		t.Helper()
+		if err := os.WriteFile(netstatData, []byte(value), 0600); err != nil {
+			t.Fatal(err)
+		}
+	}
+	writeNetstat(`{"statistics":{"interface":[{"name":"epair0","mtu":1500,"received-bytes":111}]}}`)
+	if err := os.WriteFile(filepath.Join(fixtureDir, "netstat"), []byte("#!/bin/sh\ncat "+netstatData+"\n"), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("PATH", fixtureDir+":"+os.Getenv("PATH"))
+	p.cfg.IncludedPodMetrics = []string{config.NetworkMetrics}
+	if err := p.cfg.StatsConfig.Validate(); err != nil {
+		t.Fatal(err)
+	}
+	f.fresh.Store(true)
+	close(f.release)
+	ss.update()
+	// Exercise a previously returned pod and nested metrics while periodic and
+	// on-demand collectors publish newer values, like a gRPC serializer.
+	ss.collectionPeriod = 0
+	heldPod := ss.StatsForSandbox(sb)
+	held := ss.MetricsForPodSandbox(sb)
+	lookupNetwork := func(m *SandboxMetrics) uint64 {
+		t.Helper()
+		for _, v := range m.GetMetric().Metrics {
+			if v.GetName() == "container_network_receive_bytes_total" {
+				return v.GetValue().GetValue()
+			}
+		}
+		t.Fatal("network metric missing")
+		return 0
+	}
+	if got := lookupNetwork(held); got != 111 {
+		t.Fatalf("old network sample=%d", got)
+	}
+	held.metric.ContainerMetrics = append(held.metric.ContainerMetrics, &types.ContainerMetrics{ContainerId: "retained-sentinel"})
+	initialPod, err := json.Marshal(heldPod)
+	if err != nil {
+		t.Fatal(err)
+	}
+	initialMetric, err := json.Marshal(held.GetMetric())
+	if err != nil {
+		t.Fatal(err)
+	}
+	writeNetstat(`{"statistics":{"interface":[{"name":"epair0","mtu":1500,"received-bytes":222}]}}`)
+	done := make(chan struct{})
+	go func() {
+		for i := 0; i < 20; i++ {
+			ss.update()
+			ss.MetricsForPodSandbox(sb)
+		}
+		close(done)
+	}()
+	for i := 0; i < 2000; i++ {
+		if _, err := json.Marshal(held.GetMetric()); err != nil {
+			t.Error(err)
+			break
+		}
+		if _, err := json.Marshal(heldPod); err != nil {
+			t.Error(err)
+			break
+		}
+	}
+	<-done
+	afterPod, err := json.Marshal(heldPod)
+	if err != nil {
+		t.Fatal(err)
+	}
+	afterMetric, err := json.Marshal(held.GetMetric())
+	if err != nil {
+		t.Fatal(err)
+	}
+	if string(initialPod) != string(afterPod) {
+		t.Fatal("previous pod stats changed")
+	}
+	if got := lookupNetwork(held); got != 111 {
+		t.Fatalf("old network sample changed to %d", got)
+	}
+	if got := lookupNetwork(ss.MetricsForPodSandbox(sb)); got != 222 {
+		t.Fatalf("new network sample=%d", got)
+	}
+	if string(initialMetric) != string(afterMetric) {
+		t.Fatal("previous nested metrics changed")
+	}
+}
