--- /dev/null
+++ pkg/kubelet/cadvisor/topology_freebsd_test.go
@@ -0,0 +1,282 @@
+//go:build freebsd
+
+package cadvisor
+
+import (
+	"errors"
+	"reflect"
+	"strings"
+	"testing"
+
+	cadvisorapi "github.com/google/cadvisor/info/v1"
+)
+
+func topologyFixture(ids []int, packages, cores []int, domains [][]int) topologySnapshot {
+	s := topologySnapshot{MountIdentity: "test-fsid", Count: len(ids), Online: ids, Allowed: append([]int{}, ids...), Domains: domains, Physical: map[int]physicalCPU{}}
+	for i, id := range ids {
+		p := physicalCPU{Package: packages[i], Core: cores[i]}
+		for j, other := range ids {
+			if packages[j] == packages[i] {
+				p.PackageCPUs = append(p.PackageCPUs, other)
+				if cores[j] == cores[i] {
+					p.Threads = append(p.Threads, other)
+				}
+			}
+		}
+		s.Physical[id] = p
+	}
+	return s
+}
+func topologyTwoCore() topologySnapshot {
+	return topologyFixture([]int{0, 1}, []int{0, 0}, []int{0, 1}, [][]int{{0, 1}})
+}
+
+func TestFreeBSDTopologyValidation(t *testing.T) {
+	for _, tc := range []struct {
+		name           string
+		fixture        func() topologySnapshot
+		cores, sockets int
+		bad            bool
+	}{
+		{"UP sentinel", func() topologySnapshot { return topologyFixture([]int{0}, []int{-1}, []int{0}, [][]int{{0}}) }, 1, 1, false},
+		{"two core", topologyTwoCore, 2, 1, false},
+		{"SMT", func() topologySnapshot {
+			return topologyFixture([]int{0, 1, 2, 3}, []int{0, 0, 0, 0}, []int{0, 0, 1, 1}, [][]int{{0, 1, 2, 3}})
+		}, 2, 1, false},
+		{"two sockets repeated core IDs", func() topologySnapshot {
+			return topologyFixture([]int{0, 1}, []int{3, 7}, []int{0, 0}, [][]int{{0}, {1}})
+		}, 2, 2, false},
+		{"sparse IDs", func() topologySnapshot {
+			return topologyFixture([]int{2, 7}, []int{0, 0}, []int{3, 9}, [][]int{{2, 7}})
+		}, 2, 1, false},
+		{"memory-only domain", func() topologySnapshot { s := topologyTwoCore(); s.Domains = append(s.Domains, []int{}); return s }, 2, 1, false},
+		{"restricted allowed", func() topologySnapshot { s := topologyTwoCore(); s.Allowed = []int{0}; return s }, 0, 0, true},
+		{"unknown package", func() topologySnapshot {
+			s := topologyTwoCore()
+			p := s.Physical[0]
+			p.Package = -1
+			s.Physical[0] = p
+			return s
+		}, 0, 0, true},
+		{"unknown core", func() topologySnapshot {
+			s := topologyTwoCore()
+			p := s.Physical[0]
+			p.Core = -1
+			s.Physical[0] = p
+			return s
+		}, 0, 0, true},
+		{"missing physical CPU", func() topologySnapshot { s := topologyTwoCore(); delete(s.Physical, 1); return s }, 0, 0, true},
+		{"asymmetric siblings", func() topologySnapshot {
+			s := topologyTwoCore()
+			p := s.Physical[0]
+			p.Threads = []int{0, 1}
+			s.Physical[0] = p
+			return s
+		}, 0, 0, true},
+		{"offline package sibling", func() topologySnapshot {
+			s := topologyTwoCore()
+			p := s.Physical[0]
+			p.PackageCPUs = []int{0, 1, 2}
+			s.Physical[0] = p
+			return s
+		}, 0, 0, true},
+		{"domain overlap", func() topologySnapshot { s := topologyTwoCore(); s.Domains = [][]int{{0, 1}, {1}}; return s }, 0, 0, true},
+		{"domain hole", func() topologySnapshot { s := topologyTwoCore(); s.Domains = [][]int{{0}}; return s }, 0, 0, true},
+		{"domain absent CPU", func() topologySnapshot { s := topologyTwoCore(); s.Domains = [][]int{{0, 1, 2}}; return s }, 0, 0, true},
+		{"core crosses domains", func() topologySnapshot {
+			return topologyFixture([]int{0, 1}, []int{0, 0}, []int{0, 0}, [][]int{{0}, {1}})
+		}, 0, 0, true},
+		{"count mismatch", func() topologySnapshot { s := topologyTwoCore(); s.Count = 3; return s }, 0, 0, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			s := tc.fixture()
+			nodes, cores, sockets, err := validateFreeBSDTopology(s)
+			if (err != nil) != tc.bad {
+				t.Fatalf("error=%v", err)
+			}
+			if tc.bad {
+				return
+			}
+			if cores != tc.cores || sockets != tc.sockets {
+				t.Fatalf("cores=%d sockets=%d", cores, sockets)
+			}
+			got := map[int]bool{}
+			for _, n := range nodes {
+				for _, c := range n.Cores {
+					for _, cpu := range c.Threads {
+						if got[cpu] {
+							t.Fatal("duplicate reported CPU")
+						}
+						got[cpu] = true
+						expected := s.Physical[cpu]
+						socket := expected.Package
+						if socket == -1 {
+							socket = 0
+						}
+						if c.Id != expected.Core || c.SocketID != socket || !reflect.DeepEqual(c.Threads, expected.Threads) {
+							t.Fatal("invented physical identity")
+						}
+						found := false
+						for _, id := range s.Domains[n.Id] {
+							if id == cpu {
+								found = true
+							}
+						}
+						if !found {
+							t.Fatal("wrong NUMA domain")
+						}
+					}
+				}
+			}
+			if len(got) != s.Count {
+				t.Fatal("missing reported CPUs")
+			}
+		})
+	}
+}
+
+func TestFreeBSDTopologyCPUList(t *testing.T) {
+	for _, tc := range []struct {
+		input string
+		want  []int
+	}{
+		{"0-1,7\n", []int{0, 1, 7}}, {"2", []int{2}},
+		{"", nil}, {"-1", nil}, {"1-0", nil}, {"0,0", nil}, {"1-2,2-3", nil},
+		{"0,", nil}, {"a", nil}, {"1 -2", nil}, {"4096", nil}, {"1-2-3", nil},
+	} {
+		t.Run(tc.input, func(t *testing.T) {
+			got, err := topologyCPUList(tc.input)
+			if tc.want == nil {
+				if err == nil {
+					t.Fatal("accepted malformed list")
+				}
+			} else if err != nil || !reflect.DeepEqual(got, tc.want) {
+				t.Fatalf("%v %v", got, err)
+			}
+		})
+	}
+}
+
+func TestFreeBSDTopologyObservationAndCapacity(t *testing.T) {
+	for _, kind := range []string{"stable", "absent linsysfs", "changed topology", "changed mount", "capacity changed"} {
+		t.Run(kind, func(t *testing.T) {
+			calls := 0
+			read := func() (topologySnapshot, error) {
+				calls++
+				s := topologyTwoCore()
+				switch kind {
+				case "absent linsysfs":
+					return s, errors.New("no trusted linsysfs")
+				case "changed topology":
+					if calls == 2 {
+						s.Allowed = []int{0}
+					}
+				case "changed mount":
+					if calls == 2 {
+						s.MountIdentity = "replacement"
+					}
+				}
+				return s, nil
+			}
+			info := &cadvisorapi.MachineInfo{NumCores: 2, NumPhysicalCores: 2, MemoryCapacity: 1234, MachineID: "keep"}
+			if kind == "capacity changed" {
+				info.NumCores = 3
+			}
+			before := *info
+			err := applyFreeBSDTopology(info, read)
+			if kind == "stable" {
+				if err != nil || len(info.Topology) != 1 || info.NumSockets != 1 {
+					t.Fatalf("%+v %v", info, err)
+				}
+				return
+			}
+			if err == nil {
+				t.Fatal("accepted unavailable/unstable topology")
+			}
+			if !reflect.DeepEqual(before, *info) {
+				t.Fatal("failure changed valid capacity or published partial topology")
+			}
+		})
+	}
+}
+
+func TestFreeBSDTopologyMountIdentity(t *testing.T) {
+	for _, tc := range []struct {
+		name, kind, path, id string
+		owner                uint32
+		bad                  bool
+	}{
+		{"exact", "linsysfs", physicalTopologyRoot, "fsid", 0, false},
+		{"ordinary directory", "ufs", physicalTopologyRoot, "fsid", 0, true},
+		{"ancestor mount", "linsysfs", "/compat/linux", "fsid", 0, true},
+		{"nested mount", "linsysfs", physicalTopologyRoot + "/devices", "fsid", 0, true},
+		{"nonroot mount", "linsysfs", physicalTopologyRoot, "fsid", 1001, true},
+		{"no identity", "linsysfs", physicalTopologyRoot, "", 0, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			id, err := topologyMountIdentity(tc.kind, tc.path, tc.owner, tc.id)
+			if (err != nil) != tc.bad {
+				t.Fatalf("%v", err)
+			}
+			if !tc.bad && id != tc.id {
+				t.Fatal("lost filesystem identity")
+			}
+		})
+	}
+}
+
+func TestFreeBSDTopologyBoundedRead(t *testing.T) {
+	reader := strings.NewReader(strings.Repeat("x", 65538))
+	if _, err := readTopologyValue(reader); err == nil {
+		t.Fatal("accepted oversized input")
+	}
+	if reader.Len() != 1 {
+		t.Fatalf("read beyond bound: remaining=%d", reader.Len())
+	}
+	got, err := readTopologyValue(strings.NewReader(" 0-1\n"))
+	if err != nil || got != "0-1" {
+		t.Fatalf("%q %v", got, err)
+	}
+}
+
+func TestFreeBSDTopologyPhysicalReadGate(t *testing.T) {
+	for _, tc := range []struct {
+		name      string
+		mutate    func(*topologySnapshot)
+		failRead  bool
+		wantCalls int
+		bad       bool
+	}{
+		{"valid", func(*topologySnapshot) {}, false, 2, false},
+		{"restricted", func(s *topologySnapshot) { s.Allowed = []int{0} }, false, 0, true},
+		{"count", func(s *topologySnapshot) { s.Count = 3 }, false, 0, true},
+		{"domain overlap", func(s *topologySnapshot) { s.Domains = [][]int{{0, 1}, {1}} }, false, 0, true},
+		{"domain hole", func(s *topologySnapshot) { s.Domains = [][]int{{0}} }, false, 0, true},
+		{"bad ID", func(s *topologySnapshot) { s.Online = []int{0, 4096}; s.Allowed = s.Online }, false, 0, true},
+		{"physical read error", func(*topologySnapshot) {}, true, 2, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			s := topologyTwoCore()
+			original := s.Physical
+			s.Physical = nil
+			tc.mutate(&s)
+			calls := 0
+			err := populateFreeBSDPhysicalTopology(&s, func(id int) (physicalCPU, error) {
+				calls++
+				if tc.failRead && calls == 2 {
+					return physicalCPU{}, errors.New("injected read failure")
+				}
+				return original[id], nil
+			})
+			if (err != nil) != tc.bad || calls != tc.wantCalls {
+				t.Fatalf("calls=%d err=%v", calls, err)
+			}
+			if tc.bad && s.Physical != nil {
+				t.Fatal("failed acquisition published partial physical topology")
+			}
+			if !tc.bad && !reflect.DeepEqual(s.Physical, original) {
+				t.Fatal("physical data changed")
+			}
+		})
+	}
+}
