--- pkg/kubelet/kuberuntime/kuberuntime_sandbox_test.go.orig
+++ pkg/kubelet/kuberuntime/kuberuntime_sandbox_test.go
@@ -20,6 +20,7 @@
 	"fmt"
 	"os"
 	"path/filepath"
+	"runtime"
 	"testing"
 
 	"github.com/stretchr/testify/assert"
@@ -100,35 +101,40 @@
 	_, _, m, err := createTestRuntimeManager(tCtx)
 	require.NoError(t, err)
 
+	expectedDefault := v1.SeccompProfileTypeRuntimeDefault
+	if runtime.GOOS == "freebsd" {
+		expectedDefault = v1.SeccompProfileTypeUnconfined
+	}
+
 	tests := []struct {
 		description     string
 		pod             *v1.Pod
 		expectedProfile v1.SeccompProfileType
 	}{
 		{
-			description:     "no seccomp defined at pod level should return runtime/default",
+			description:     "no seccomp defined at pod level should return the platform sandbox default",
 			pod:             newSeccompPod(nil, nil, "", "runtime/default"),
-			expectedProfile: v1.SeccompProfileTypeRuntimeDefault,
+			expectedProfile: expectedDefault,
 		},
 		{
 			description:     "seccomp field defined at pod level should not be honoured",
 			pod:             newSeccompPod(&v1.SeccompProfile{Type: v1.SeccompProfileTypeUnconfined}, nil, "", ""),
-			expectedProfile: v1.SeccompProfileTypeRuntimeDefault,
+			expectedProfile: expectedDefault,
 		},
 		{
 			description:     "seccomp field defined at container level should not be honoured",
 			pod:             newSeccompPod(nil, &v1.SeccompProfile{Type: v1.SeccompProfileTypeUnconfined}, "", ""),
-			expectedProfile: v1.SeccompProfileTypeRuntimeDefault,
+			expectedProfile: expectedDefault,
 		},
 		{
 			description:     "seccomp annotation defined at pod level should not be honoured",
 			pod:             newSeccompPod(nil, nil, "unconfined", ""),
-			expectedProfile: v1.SeccompProfileTypeRuntimeDefault,
+			expectedProfile: expectedDefault,
 		},
 		{
 			description:     "seccomp annotation defined at container level should not be honoured",
 			pod:             newSeccompPod(nil, nil, "", "unconfined"),
-			expectedProfile: v1.SeccompProfileTypeRuntimeDefault,
+			expectedProfile: expectedDefault,
 		},
 	}
 
