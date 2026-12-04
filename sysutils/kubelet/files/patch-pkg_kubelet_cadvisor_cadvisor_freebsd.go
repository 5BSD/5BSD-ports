--- pkg/kubelet/cadvisor/cadvisor_freebsd.go.orig
+++ pkg/kubelet/cadvisor/cadvisor_freebsd.go
@@ -28,6 +28,7 @@
 	"bytes"
 	"context"
 	"fmt"
+	"math"
 	"os"
 	"strconv"
 	"strings"
@@ -89,7 +90,13 @@
 }
 
 func (cc *cadvisorClient) VersionInfo() (*cadvisorapi.VersionInfo, error) {
-	return &cadvisorapi.VersionInfo{}, nil
+	kernel, image, err := freeBSDVersion(func(name string) (string, error) {
+		return unix.Sysctl(name)
+	}, os.ReadFile)
+	if err != nil {
+		return nil, err
+	}
+	return &cadvisorapi.VersionInfo{KernelVersion: kernel, ContainerOsVersion: image}, nil
 }
 
 func (cc *cadvisorClient) SubcontainerInfo(name string, req *cadvisorapi.ContainerInfoRequest) (map[string]*cadvisorapi.ContainerInfo, error) {
@@ -102,6 +109,14 @@
 		return nil, err
 	}
 
+	bootID, err := freeBSDBootID(func(name string) ([]byte, error) {
+		return unix.SysctlRaw(name)
+	})
+	if err != nil {
+		// Identity metadata failure must not zero otherwise valid capacity.
+		klog.ErrorS(err, "Unable to read node boot ID")
+	}
+
 	memTotal, _, err := getMemInfo()
 	if err != nil {
 		return nil, err
@@ -117,13 +132,18 @@
 		return nil, err
 	}
 
-	return &cadvisorapi.MachineInfo{
+	info := &cadvisorapi.MachineInfo{
 		NumCores:         int(cores),
 		NumPhysicalCores: int(physCores),
-		NumSockets:       1,
 		MemoryCapacity:   uint64(memTotal),
 		MachineID:        hostname,
-	}, nil
+		BootID:           bootID,
+	}
+	if err := applyFreeBSDTopology(info, readFreeBSDTopologySnapshot); err != nil {
+		// Optional physical topology must not disable default-policy workloads.
+		klog.V(2).InfoS("Physical CPU topology unavailable; retaining capacity without topology", "reason", err)
+	}
+	return info, nil
 }
 
 func (cc *cadvisorClient) ImagesFsInfo(context.Context) (cadvisorapiv2.FsInfo, error) {
@@ -153,14 +173,36 @@
 		return cadvisorapiv2.FsInfo{}, err
 	}
 
+	return fsInfoFromStatfs(&stat, time.Now())
+}
+
+func fsInfoFromStatfs(stat *unix.Statfs_t, sampleTime time.Time) (cadvisorapiv2.FsInfo, error) {
+	if stat.Bsize == 0 || stat.Bfree > stat.Blocks || stat.Blocks > ^uint64(0)/stat.Bsize {
+		return cadvisorapiv2.FsInfo{}, fmt.Errorf("invalid filesystem block counts")
+	}
+	available := uint64(0)
+	if stat.Bavail > 0 {
+		available = uint64(stat.Bavail)
+		if available > stat.Blocks || available > ^uint64(0)/stat.Bsize {
+			return cadvisorapiv2.FsInfo{}, fmt.Errorf("invalid available filesystem blocks")
+		}
+	}
+	// A filesystem may omit inode accounting or return inconsistent values.
+	// Preserve byte statistics in that case and leave inode counts unknown.
+	var inodes, inodesFree *uint64
+	if stat.Files > 0 && stat.Files <= math.MaxInt64 && stat.Ffree >= 0 && uint64(stat.Ffree) <= stat.Files {
+		total, free := stat.Files, uint64(stat.Ffree)
+		inodes, inodesFree = &total, &free
+	}
 	return cadvisorapiv2.FsInfo{
+		Inodes:     inodes,
+		InodesFree: inodesFree,
+		Timestamp:  sampleTime,
 		Device:     toString(stat.Mntfromname[:]),
 		Mountpoint: toString(stat.Mntonname[:]),
 		Capacity:   stat.Blocks * stat.Bsize,
-		Available:  uint64(stat.Bavail) * stat.Bsize,
-		Usage:      (stat.Blocks - uint64(stat.Bavail)) * stat.Bsize,
-		Inodes:     nil,
-		InodesFree: nil,
+		Available:  available * stat.Bsize,
+		Usage:      (stat.Blocks - stat.Bfree) * stat.Bsize,
 	}, nil
 }
 
@@ -191,6 +233,9 @@
 		return nil, err
 	}
 	cpu, err := getCPUTime()
+	if err != nil {
+		return nil, fmt.Errorf("read CPU accounting: %w", err)
+	}
 
 	physmem, err := unix.SysctlUint64("hw.physmem")
 	if err != nil {
@@ -210,7 +255,7 @@
 	if val, ok := entries["pcpu"]; ok {
 		stats.CpuInst = &cadvisorapiv2.CpuInstStats{
 			Usage: cadvisorapiv2.CpuInstUsage{
-				Total: (val / 100.0) * 1000000000,
+				Total: cpuPercentToNanoCores(val),
 			},
 		}
 	}
@@ -256,40 +301,16 @@
 }
 
 func getCPUTime() (*cputime, error) {
-	const states = 5
-
 	clockb, err := unix.SysctlRaw("kern.clockrate")
 	if err != nil {
 		return nil, err
 	}
-	clock := *(*clockinfo)(unsafe.Pointer(&clockb[0]))
 	cpb, err := unix.SysctlRaw("kern.cp_time")
 	if err != nil {
 		return nil, err
 	}
+	return decodeCPUTime(clockb, cpb, strconv.IntSize/8)
 
-	var cpufreq float64
-	if clock.stathz > 0 {
-		cpufreq = float64(clock.stathz)
-	} else {
-		cpufreq = float64(clock.hz)
-	}
-	var times []float64
-	for len(cpb) >= int(unsafe.Sizeof(int(0))) {
-		t := *(*int)(unsafe.Pointer(&cpb[0]))
-		times = append(times, float64(t)/cpufreq)
-		cpb = cpb[unsafe.Sizeof(int(0)):]
-	}
-
-	cpu := &cputime{
-		user: times[0],
-		nice: times[0],
-		sys:  times[0],
-		intr: times[0],
-		idle: times[0],
-	}
-
-	return cpu, nil
 }
 
 func getRacct(filter string) (map[string]uint64, error) {
@@ -304,7 +325,7 @@
 		uintptr(unsafe.Pointer(&buf[0])),
 		uintptr(len(buf)), 0, 0)
 	if errno != 0 {
-		return nil, fmt.Errorf("error calling rctl_get_racct with filter %s: %v", errno)
+		return nil, fmt.Errorf("error calling rctl_get_racct with filter %s: %v", filter, errno)
 	}
 	len := bytes.IndexByte(buf[:], byte(0))
 	entries := strings.Split(string(buf[:len]), ",")
