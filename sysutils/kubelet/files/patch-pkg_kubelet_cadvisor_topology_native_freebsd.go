--- /dev/null
+++ pkg/kubelet/cadvisor/topology_native_freebsd.go
@@ -0,0 +1,217 @@
+//go:build freebsd && cgo && amd64
+
+package cadvisor
+
+/*
+#include <sys/types.h>
+#include <sys/cpuset.h>
+#include <errno.h>
+static int topology_mask(int kind, int domain, unsigned char *out, size_t count) {
+ cpuset_t set;
+ int level = kind == 0 ? CPU_LEVEL_ROOT : CPU_LEVEL_WHICH;
+ int which = kind == 2 ? CPU_WHICH_DOMAIN : CPU_WHICH_PID;
+ if (CPU_SETSIZE > count) return EOVERFLOW;
+ CPU_ZERO(&set);
+ if (cpuset_getaffinity(level, which, kind == 2 ? domain : -1, sizeof(set), &set) != 0) return errno;
+ for (int i=0; i<CPU_SETSIZE; i++) out[i] = CPU_ISSET(i, &set) ? 1 : 0;
+ return 0;
+}
+*/
+import "C"
+
+import (
+	"fmt"
+	"os"
+	"path/filepath"
+	"strconv"
+	"strings"
+	"syscall"
+	"unsafe"
+
+	"golang.org/x/sys/unix"
+)
+
+func readTopologyMask(kind, domain int) ([]int, error) {
+	var bits [topologyMaxCPU + 1]byte
+	errno := C.topology_mask(C.int(kind), C.int(domain), (*C.uchar)(unsafe.Pointer(&bits[0])), C.size_t(len(bits)))
+	if errno != 0 {
+		return nil, syscall.Errno(errno)
+	}
+	ids := []int{}
+	for id, b := range bits {
+		if b != 0 {
+			ids = append(ids, id)
+		}
+	}
+	return ids, nil
+}
+
+// No automatic mounting. This exact root must be a trusted linsysfs mount.
+// Root compromise/mount replacement is outside this observation's threat model.
+func trustedTopologyRoot() (string, error) {
+	for path := physicalTopologyRoot; ; path = filepath.Dir(path) {
+		info, err := os.Lstat(path)
+		if err != nil {
+			return "", err
+		}
+		st, ok := info.Sys().(*syscall.Stat_t)
+		if !ok || !info.IsDir() || st.Uid != 0 || info.Mode().Perm()&0022 != 0 {
+			return "", fmt.Errorf("untrusted topology root ancestor %s", path)
+		}
+		if path == "/" {
+			break
+		}
+	}
+	return topologyFilesystemIdentity(physicalTopologyRoot)
+}
+
+func topologyFilesystemIdentity(path string) (string, error) {
+	var st unix.Statfs_t
+	if err := unix.Statfs(path, &st); err != nil {
+		return "", err
+	}
+	return topologyStatfsIdentity(&st)
+}
+
+func topologyStatfsIdentity(st *unix.Statfs_t) (string, error) {
+	cstr := func(b []byte) string {
+		v := make([]byte, 0, len(b))
+		for _, c := range b {
+			if c == 0 {
+				break
+			}
+			v = append(v, byte(c))
+		}
+		return string(v)
+	}
+	return topologyMountIdentity(cstr(st.Fstypename[:]), cstr(st.Mntonname[:]), st.Owner, fmt.Sprintf("%v/%d", st.Fsid, st.Type))
+}
+
+func readFreeBSDTopologySnapshot() (topologySnapshot, error) {
+	s := topologySnapshot{}
+	identity, err := trustedTopologyRoot()
+	if err != nil {
+		return s, err
+	}
+	s.MountIdentity = identity
+	count, err := unix.SysctlUint32("kern.smp.cpus")
+	if err != nil {
+		return s, err
+	}
+	s.Count = int(count)
+	domains, err := unix.SysctlUint32("vm.ndomains")
+	if err != nil {
+		return s, err
+	}
+	if domains < 1 || domains > 256 {
+		return s, fmt.Errorf("invalid NUMA domain count")
+	}
+	s.Online, err = readTopologyMask(0, 0)
+	if err != nil {
+		return s, err
+	}
+	s.Allowed, err = readTopologyMask(1, 0)
+	if err != nil {
+		return s, err
+	}
+	for i := 0; i < int(domains); i++ {
+		mask, e := readTopologyMask(2, i)
+		if e != nil {
+			return s, e
+		}
+		s.Domains = append(s.Domains, mask)
+	}
+	err = populateFreeBSDPhysicalTopology(&s, func(id int) (physicalCPU, error) {
+		base := fmt.Sprintf("%s/devices/system/cpu/cpu%d/topology", physicalTopologyRoot, id)
+		// Reject symlinks in every path component below the checked mount too.
+		for path := base; path != physicalTopologyRoot; path = filepath.Dir(path) {
+			info, e := os.Lstat(path)
+			if e != nil {
+				return physicalCPU{}, e
+			}
+			if !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
+				return physicalCPU{}, fmt.Errorf("invalid topology directory")
+			}
+		}
+		fsid, e := topologyFilesystemIdentity(base)
+		if e != nil {
+			return physicalCPU{}, e
+		}
+		if fsid != s.MountIdentity {
+			return physicalCPU{}, fmt.Errorf("CPU topology directory is on a different filesystem")
+		}
+		read := func(name string) (string, error) {
+			path := filepath.Join(base, name)
+			fd, e := unix.Open(path, unix.O_RDONLY|unix.O_CLOEXEC|unix.O_NOFOLLOW, 0)
+			if e != nil {
+				return "", e
+			}
+			file := os.NewFile(uintptr(fd), path)
+			defer file.Close()
+			info, e := file.Stat()
+			if e != nil {
+				return "", e
+			}
+			if !info.Mode().IsRegular() {
+				return "", fmt.Errorf("invalid topology file")
+			}
+			var st unix.Statfs_t
+			if e = unix.Fstatfs(fd, &st); e != nil {
+				return "", e
+			}
+			identity, e := topologyStatfsIdentity(&st)
+			if e != nil {
+				return "", e
+			}
+			if identity != s.MountIdentity {
+				return "", fmt.Errorf("topology file filesystem changed")
+			}
+			return readTopologyValue(file)
+		}
+
+		number := func(name string) (int, error) {
+			text, e := read(name)
+			if e != nil {
+				return 0, e
+			}
+			if text != "-1" && (text == "" || strings.Trim(text, "0123456789") != "") {
+				return 0, fmt.Errorf("malformed physical ID")
+			}
+			n, e := strconv.Atoi(text)
+			if e != nil || n < -1 || n > topologyMaxCPU {
+				return 0, fmt.Errorf("physical ID out of range")
+			}
+			return n, nil
+		}
+		p := physicalCPU{}
+		p.Package, err = number("physical_package_id")
+		if err != nil {
+			return physicalCPU{}, err
+		}
+		p.Core, err = number("core_id")
+		if err != nil {
+			return physicalCPU{}, err
+		}
+		text, e := read("thread_siblings_list")
+		if e != nil {
+			return physicalCPU{}, e
+		}
+		p.Threads, err = topologyCPUList(text)
+		if err != nil {
+			return physicalCPU{}, err
+		}
+		text, e = read("core_siblings_list")
+		if e != nil {
+			return physicalCPU{}, e
+		}
+		p.PackageCPUs, err = topologyCPUList(text)
+		if err != nil {
+			return physicalCPU{}, err
+		}
+		return p, nil
+	})
+	if err != nil {
+		return s, err
+	}
+	return s, nil
+}
