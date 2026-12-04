--- pkg/kubelet/cadvisor/cpu_time_freebsd_test.go.orig
+++ pkg/kubelet/cadvisor/cpu_time_freebsd_test.go
@@ -0,0 +1,83 @@
+//go:build freebsd
+
+package cadvisor
+
+import (
+	"encoding/binary"
+	"testing"
+)
+
+func cpuFixture(width int, hz, stathz uint32) ([]byte, []byte) {
+	clock := make([]byte, 20)
+	binary.NativeEndian.PutUint32(clock[0:4], hz)
+	binary.NativeEndian.PutUint32(clock[12:16], stathz)
+	counters := make([]byte, 5*width)
+	for i, ticks := range []uint64{10, 20, 30, 40, 50} {
+		if width == 8 {
+			binary.NativeEndian.PutUint64(counters[i*width:], ticks)
+		} else {
+			binary.NativeEndian.PutUint32(counters[i*width:], uint32(ticks))
+		}
+	}
+	return clock, counters
+}
+func TestCPUAccountingDistinctStates(t *testing.T) {
+	for _, width := range []int{4, 8} {
+		for _, stathz := range []uint32{0, 100} {
+			hz := uint32(100)
+			if stathz > 0 {
+				hz = 1000
+			}
+			clock, counters := cpuFixture(width, hz, stathz)
+			got, err := decodeCPUTime(clock, counters, width)
+			if err != nil {
+				t.Fatal(err)
+			}
+			want := cputime{user: 0.1, nice: 0.2, sys: 0.3, intr: 0.4, idle: 0.5}
+			if *got != want {
+				t.Fatalf("width=%d stathz=%d: got %+v want %+v", width, stathz, *got, want)
+			}
+		}
+	}
+}
+func TestCPUAccountingRejectsMalformedData(t *testing.T) {
+	clock, counters := cpuFixture(8, 100, 0)
+	for _, size := range []int{0, 4, 19, 21} {
+		if _, err := decodeCPUTime(make([]byte, size), counters, 8); err == nil {
+			t.Fatalf("accepted clock size %d", size)
+		}
+	}
+	for _, size := range []int{0, 8, 39, 41} {
+		if _, err := decodeCPUTime(clock, make([]byte, size), 8); err == nil {
+			t.Fatalf("accepted counter size %d", size)
+		}
+	}
+	if _, err := decodeCPUTime(clock, counters, 2); err == nil {
+		t.Fatal("accepted invalid word width")
+	}
+	for _, hz := range []uint32{0, 0xffffffff} {
+		clock, counters = cpuFixture(8, hz, 0)
+		if _, err := decodeCPUTime(clock, counters, 8); err == nil {
+			t.Fatalf("accepted invalid clock rate %d", hz)
+		}
+	}
+}
+func TestCPUAccountingLargeCounters(t *testing.T) {
+	clock, counters := cpuFixture(8, 100, 0)
+	binary.NativeEndian.PutUint64(counters[0:8], 1<<40)
+	got, err := decodeCPUTime(clock, counters, 8)
+	if err != nil || got.user != float64(uint64(1)<<40)/100 {
+		t.Fatalf("large counter: %+v %v", got, err)
+	}
+}
+
+func TestCPUPercentPreservesPartialCores(t *testing.T) {
+	for _, tc := range []struct{ percent, want uint64 }{
+		{0, 0}, {1, 10000000}, {25, 250000000}, {99, 990000000},
+		{100, 1000000000}, {125, 1250000000}, {200, 2000000000},
+	} {
+		if got := cpuPercentToNanoCores(tc.percent); got != tc.want {
+			t.Errorf("%d percent: got %d nanocores, want %d", tc.percent, got, tc.want)
+		}
+	}
+}
