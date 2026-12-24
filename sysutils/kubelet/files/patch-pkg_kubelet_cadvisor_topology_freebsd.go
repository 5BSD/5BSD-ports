--- /dev/null
+++ pkg/kubelet/cadvisor/topology_freebsd.go
@@ -0,0 +1,261 @@
+//go:build freebsd
+
+package cadvisor
+
+import (
+	"fmt"
+	"io"
+	"reflect"
+	"sort"
+	"strconv"
+	"strings"
+
+	cadvisorapi "github.com/google/cadvisor/info/v1"
+)
+
+const topologyMaxCPU = 4095
+const physicalTopologyRoot = "/compat/linux/sys"
+
+type physicalCPU struct {
+	Package, Core        int
+	Threads, PackageCPUs []int
+}
+type topologySnapshot struct {
+	MountIdentity   string
+	Online, Allowed []int
+	Domains         [][]int
+	Physical        map[int]physicalCPU
+	Count           int
+}
+
+// Two complete matching snapshots detect ordinary affinity/domain changes.
+// This is observation, not a lock against subsequent administrator changes.
+func discoverFreeBSDTopology(read func() (topologySnapshot, error)) ([]cadvisorapi.Node, int, int, error) {
+	a, err := read()
+	if err != nil {
+		return nil, 0, 0, err
+	}
+	nodes, cores, sockets, err := validateFreeBSDTopology(a)
+	if err != nil {
+		return nil, 0, 0, err
+	}
+	b, err := read()
+	if err != nil {
+		return nil, 0, 0, err
+	}
+	if !reflect.DeepEqual(a, b) {
+		return nil, 0, 0, fmt.Errorf("CPU topology changed during observation")
+	}
+	return nodes, cores, sockets, nil
+}
+
+func topologyCPUList(text string) ([]int, error) {
+	text = strings.TrimSpace(text)
+	if len(text) == 0 || len(text) > 65536 {
+		return nil, fmt.Errorf("invalid CPU list length")
+	}
+	seen := map[int]bool{}
+	for _, part := range strings.Split(text, ",") {
+		ends := strings.Split(part, "-")
+		if len(ends) > 2 {
+			return nil, fmt.Errorf("invalid CPU range %q", part)
+		}
+		parse := func(s string) (int, error) {
+			if s == "" || strings.Trim(s, "0123456789") != "" {
+				return 0, fmt.Errorf("invalid CPU ID %q", s)
+			}
+			v, e := strconv.Atoi(s)
+			if e != nil || v > topologyMaxCPU {
+				return 0, fmt.Errorf("CPU ID out of range")
+			}
+			return v, nil
+		}
+		first, e := parse(ends[0])
+		if e != nil {
+			return nil, e
+		}
+		last := first
+		if len(ends) == 2 {
+			last, e = parse(ends[1])
+			if e != nil {
+				return nil, e
+			}
+		}
+		if last < first {
+			return nil, fmt.Errorf("reversed CPU range")
+		}
+		for id := first; id <= last; id++ {
+			if seen[id] {
+				return nil, fmt.Errorf("duplicate CPU ID")
+			}
+			seen[id] = true
+		}
+	}
+	ids := make([]int, 0, len(seen))
+	for id := range seen {
+		ids = append(ids, id)
+	}
+	sort.Ints(ids)
+	return ids, nil
+}
+
+func validateFreeBSDTopology(s topologySnapshot) ([]cadvisorapi.Node, int, int, error) {
+	fail := func(why string) ([]cadvisorapi.Node, int, int, error) {
+		return nil, 0, 0, fmt.Errorf("unavailable physical CPU topology: %s", why)
+	}
+	membership, err := topologyDomainMembership(s)
+	if err != nil {
+		return nil, 0, 0, err
+	}
+	if len(s.Physical) != s.Count {
+		return fail("missing physical CPUs")
+	}
+	type key struct{ socket, core int }
+	groups := map[key][]int{}
+	packages := map[int][]int{}
+	for _, id := range s.Online {
+		p, ok := s.Physical[id]
+		if !ok || p.Core < 0 || p.Package < -1 {
+			return fail("missing/invalid physical IDs")
+		}
+		if p.Package == -1 && !(s.Count == 1 && p.Core == 0 && reflect.DeepEqual(p.Threads, s.Online) && reflect.DeepEqual(p.PackageCPUs, s.Online)) {
+			return fail("unknown package on non-singleton CPU")
+		}
+		socket := p.Package
+		if socket == -1 {
+			socket = 0
+		} // Only the verified kernel UP sentinel above.
+		groups[key{socket, p.Core}] = append(groups[key{socket, p.Core}], id)
+		packages[socket] = append(packages[socket], id)
+	}
+	nodes := make([]cadvisorapi.Node, len(s.Domains))
+	for i := range nodes {
+		nodes[i].Id = i
+	}
+	for k, ids := range groups {
+		domain := membership[ids[0]]
+		for _, id := range ids {
+			p := s.Physical[id]
+			if membership[id] != domain {
+				return fail("one physical core spans domains")
+			}
+			if !reflect.DeepEqual(p.Threads, ids) || !reflect.DeepEqual(p.PackageCPUs, packages[k.socket]) {
+				return fail("inconsistent sibling masks or physical IDs")
+			}
+		}
+		nodes[domain].Cores = append(nodes[domain].Cores, cadvisorapi.Core{Id: k.core, SocketID: k.socket, Threads: ids})
+	}
+	for i := range nodes {
+		sort.Slice(nodes[i].Cores, func(a, b int) bool {
+			x, y := nodes[i].Cores[a], nodes[i].Cores[b]
+			if x.SocketID != y.SocketID {
+				return x.SocketID < y.SocketID
+			}
+			return x.Id < y.Id
+		})
+	}
+	// NUMA memory, distances and cache topology are not measured here.
+	return nodes, len(groups), len(packages), nil
+}
+
+// Preserve useful capacity when optional topology is unavailable. Do not publish
+// partial topology or substitute a guessed socket count.
+func applyFreeBSDTopology(info *cadvisorapi.MachineInfo, read func() (topologySnapshot, error)) error {
+	nodes, cores, sockets, err := discoverFreeBSDTopology(read)
+	if err != nil {
+		return err
+	}
+	logical := 0
+	for _, n := range nodes {
+		for _, c := range n.Cores {
+			logical += len(c.Threads)
+		}
+	}
+	if logical != info.NumCores {
+		return fmt.Errorf("CPU capacity changed during topology observation")
+	}
+	info.Topology = nodes
+	info.NumPhysicalCores = cores
+	info.NumSockets = sockets
+	return nil
+}
+
+func topologyMountIdentity(kind, mount string, owner uint32, identity string) (string, error) {
+	if kind != "linsysfs" || mount != physicalTopologyRoot || owner != 0 || identity == "" {
+		return "", fmt.Errorf("physical topology requires an exact root-owned linsysfs mount at %s", physicalTopologyRoot)
+	}
+	return identity, nil
+}
+
+func readTopologyValue(reader io.Reader) (string, error) {
+	data, err := io.ReadAll(io.LimitReader(reader, 65537))
+	if err != nil {
+		return "", err
+	}
+	if len(data) > 65536 {
+		return "", fmt.Errorf("oversize topology file")
+	}
+	return strings.TrimSpace(string(data)), nil
+}
+
+// Validate cheap native masks before any physical-file reads, and reuse the
+// same rules when accepting a finished snapshot.
+func topologyDomainMembership(s topologySnapshot) (map[int]int, error) {
+	fail := func(why string) (map[int]int, error) {
+		return nil, fmt.Errorf("unavailable physical CPU topology: %s", why)
+	}
+	validSet := func(ids []int) bool {
+		for i, id := range ids {
+			if id < 0 || id > topologyMaxCPU || (i > 0 && ids[i-1] >= id) {
+				return false
+			}
+		}
+		return true
+	}
+	if s.Count < 1 || len(s.Online) != s.Count || !validSet(s.Online) || !reflect.DeepEqual(s.Online, s.Allowed) {
+		return fail("incomplete or restricted online/allowed CPUs")
+	}
+	if len(s.Domains) == 0 || len(s.Domains) > 256 {
+		return fail("missing domains")
+	}
+	online := map[int]bool{}
+	for _, id := range s.Online {
+		online[id] = true
+	}
+	membership := map[int]int{}
+	for domain, ids := range s.Domains {
+		if !validSet(ids) {
+			return fail("invalid domain mask")
+		}
+		for _, id := range ids {
+			if !online[id] {
+				return fail("domain includes absent CPU")
+			}
+			if _, ok := membership[id]; ok {
+				return fail("overlapping domains")
+			}
+			membership[id] = domain
+		}
+	}
+	if len(membership) != s.Count {
+		return fail("domain membership hole")
+	}
+	return membership, nil
+}
+
+// Do not publish a partial physical map if a read fails halfway through.
+func populateFreeBSDPhysicalTopology(s *topologySnapshot, read func(int) (physicalCPU, error)) error {
+	if _, err := topologyDomainMembership(*s); err != nil {
+		return err
+	}
+	physical := make(map[int]physicalCPU, s.Count)
+	for _, id := range s.Online {
+		p, err := read(id)
+		if err != nil {
+			return err
+		}
+		physical[id] = p
+	}
+	s.Physical = physical
+	return nil
+}
