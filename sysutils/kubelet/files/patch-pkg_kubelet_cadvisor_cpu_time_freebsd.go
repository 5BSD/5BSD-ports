--- pkg/kubelet/cadvisor/cpu_time_freebsd.go.orig
+++ pkg/kubelet/cadvisor/cpu_time_freebsd.go
@@ -0,0 +1,50 @@
+//go:build freebsd
+
+package cadvisor
+
+import (
+	"encoding/binary"
+	"fmt"
+)
+
+// kern.clockrate is five native-endian int32 fields. kern.cp_time contains
+// five native longs in CP_USER, CP_NICE, CP_SYS, CP_INTR, CP_IDLE order.
+// Check lengths before decoding so unexpected kernel data returns an error.
+func decodeCPUTime(clock, counters []byte, wordBytes int) (*cputime, error) {
+	if len(clock) != 20 {
+		return nil, fmt.Errorf("unexpected clockinfo size %d", len(clock))
+	}
+	if wordBytes != 4 && wordBytes != 8 {
+		return nil, fmt.Errorf("unsupported CPU counter width %d", wordBytes)
+	}
+	if len(counters) != 5*wordBytes {
+		return nil, fmt.Errorf("unexpected CPU counter size %d", len(counters))
+	}
+	hz := int32(binary.NativeEndian.Uint32(clock[0:4]))
+	stathz := int32(binary.NativeEndian.Uint32(clock[12:16]))
+	frequency := hz
+	if stathz > 0 {
+		frequency = stathz
+	}
+	if frequency <= 0 {
+		return nil, fmt.Errorf("invalid CPU accounting clock rate %d", frequency)
+	}
+	var seconds [5]float64
+	for i := range seconds {
+		data := counters[i*wordBytes : (i+1)*wordBytes]
+		var ticks uint64
+		if wordBytes == 8 {
+			ticks = binary.NativeEndian.Uint64(data)
+		} else {
+			ticks = uint64(binary.NativeEndian.Uint32(data))
+		}
+		seconds[i] = float64(ticks) / float64(frequency)
+	}
+	return &cputime{user: seconds[0], nice: seconds[1], sys: seconds[2], intr: seconds[3], idle: seconds[4]}, nil
+}
+
+// rctl_get_racct exports pcpu in whole percentage points. Scale before
+// losing the fractional-core portion: 25 percent is 250 million nanocores.
+func cpuPercentToNanoCores(percent uint64) uint64 {
+	return percent * 10000000
+}
