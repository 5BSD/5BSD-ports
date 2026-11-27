--- /dev/null
+++ pkg/kubelet/eviction/emptydir_unknown_test.go
@@ -0,0 +1,30 @@
+package eviction
+
+import (
+	v1 "k8s.io/api/core/v1"
+	"k8s.io/apimachinery/pkg/api/resource"
+	"k8s.io/client-go/tools/record"
+	"k8s.io/klog/v2"
+	statsapi "k8s.io/kubelet/pkg/apis/stats/v1alpha1"
+	"testing"
+)
+
+func TestEmptyDirUnknownAndKnownUsage(t *testing.T) {
+	limit := resource.MustParse("100")
+	pod := &v1.Pod{Spec: v1.PodSpec{Volumes: []v1.Volume{{Name: "data", VolumeSource: v1.VolumeSource{EmptyDir: &v1.EmptyDirVolumeSource{SizeLimit: &limit}}}}}}
+	for _, tc := range []struct {
+		name  string
+		used  *uint64
+		evict bool
+	}{{"unknown", nil, false}, {"at-limit", ptrUint64(100), false}, {"above-limit", ptrUint64(101), true}} {
+		t.Run(tc.name, func(t *testing.T) {
+			killer := &mockPodKiller{}
+			m := &managerImpl{killPodFunc: killer.killPodNow, recorder: &record.FakeRecorder{}}
+			got := m.emptyDirLimitEviction(klog.Background(), statsapi.PodStats{VolumeStats: []statsapi.VolumeStats{{Name: "data", FsStats: statsapi.FsStats{UsedBytes: tc.used}}}}, pod)
+			if got != tc.evict || (killer.pod != nil) != tc.evict {
+				t.Fatalf("evicted=%v killed=%v", got, killer.pod != nil)
+			}
+		})
+	}
+}
+func ptrUint64(v uint64) *uint64 { return &v }
