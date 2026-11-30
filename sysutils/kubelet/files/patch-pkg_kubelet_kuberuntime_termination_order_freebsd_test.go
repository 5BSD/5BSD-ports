--- pkg/kubelet/kuberuntime/termination_order_freebsd_test.go.orig
+++ pkg/kubelet/kuberuntime/termination_order_freebsd_test.go
@@ -0,0 +1,55 @@
+//go:build freebsd
+
+package kuberuntime
+
+import (
+	v1 "k8s.io/api/core/v1"
+	"reflect"
+	"sync"
+	"testing"
+	"time"
+)
+
+// Check the behavioral contract without treating scheduler latency as a
+// required elapsed time. Keep the upstream timing tests unchanged.
+func TestFreeBSDTerminationDependencyOrder(t *testing.T) {
+	restart := v1.ContainerRestartPolicyAlways
+	pod := &v1.Pod{Spec: v1.PodSpec{
+		Containers: []v1.Container{{Name: "main"}},
+		InitContainers: []v1.Container{
+			{Name: "sc1", RestartPolicy: &restart},
+			{Name: "sc2", RestartPolicy: &restart},
+			{Name: "sc3", RestartPolicy: &restart},
+		},
+	}}
+	names := []string{"main", "sc1", "sc2", "sc3"}
+	ordering := newTerminationOrdering(pod, names)
+	var mu sync.Mutex
+	var released []string
+	var wg sync.WaitGroup
+	start := make(chan struct{})
+	for _, name := range names {
+		wg.Add(1)
+		go func(name string) {
+			defer wg.Done()
+			<-start
+			ordering.waitForTurn(name, 30)
+			mu.Lock()
+			released = append(released, name)
+			mu.Unlock()
+			ordering.containerTerminated(name)
+		}(name)
+	}
+	close(start)
+	done := make(chan struct{})
+	go func() { wg.Wait(); close(done) }()
+	select {
+	case <-done:
+	case <-time.After(35 * time.Second):
+		t.Fatal("termination dependencies did not complete")
+	}
+	want := []string{"main", "sc3", "sc2", "sc1"}
+	if !reflect.DeepEqual(released, want) {
+		t.Fatalf("termination release order %v, want %v", released, want)
+	}
+}
