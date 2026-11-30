--- /dev/null
+++ pkg/minikube/cruntime/containerd_preload_test.go
@@ -0,0 +1,32 @@
+package cruntime
+
+import (
+	"k8s.io/minikube/pkg/minikube/command"
+	"testing"
+)
+
+func TestContainerdPreloadWorkloadGuard(t *testing.T) {
+	for _, tc := range []struct {
+		name               string
+		outputs            map[string]string
+		populated, failure bool
+	}{
+		{"new-runtime", map[string]string{"sudo ctr namespaces list --quiet": ""}, false, false},
+		{"empty-namespace", map[string]string{"sudo ctr namespaces list --quiet": "k8s.io\n", "sudo ctr --namespace k8s.io containers list --quiet": "", "sudo ctr --namespace k8s.io tasks list --quiet": ""}, false, false},
+		{"stopped-container", map[string]string{"sudo ctr namespaces list --quiet": "k8s.io\n", "sudo ctr --namespace k8s.io containers list --quiet": "container-id\n"}, true, false},
+		{"orphan-task", map[string]string{"sudo ctr namespaces list --quiet": "k8s.io\n", "sudo ctr --namespace k8s.io containers list --quiet": "", "sudo ctr --namespace k8s.io tasks list --quiet": "orphan-id\n"}, true, false},
+		{"other-namespace", map[string]string{"sudo ctr namespaces list --quiet": "custom\n", "sudo ctr --namespace custom containers list --quiet": "container-id\n"}, true, false},
+		{"namespace-error", map[string]string{}, false, true},
+		{"container-error", map[string]string{"sudo ctr namespaces list --quiet": "k8s.io\n"}, false, true},
+		{"task-error", map[string]string{"sudo ctr namespaces list --quiet": "k8s.io\n", "sudo ctr --namespace k8s.io containers list --quiet": ""}, false, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			runner := command.NewFakeCommandRunner()
+			runner.SetCommandToOutput(tc.outputs)
+			got, err := containerdHasWorkloads(runner)
+			if got != tc.populated || (err != nil) != tc.failure {
+				t.Fatalf("got populated=%v err=%v; want populated=%v failure=%v", got, err, tc.populated, tc.failure)
+			}
+		})
+	}
+}
