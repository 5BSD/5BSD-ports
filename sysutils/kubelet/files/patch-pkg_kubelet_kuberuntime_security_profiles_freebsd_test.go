--- /dev/null
+++ pkg/kubelet/kuberuntime/security_profiles_freebsd_test.go
@@ -0,0 +1,61 @@
+package kuberuntime
+
+import (
+	v1 "k8s.io/api/core/v1"
+	runtimeapi "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"path/filepath"
+	"testing"
+)
+
+// Sandbox defaults must not erase an explicit workload confinement request.
+func TestFreeBSDWorkloadSeccompPreserved(t *testing.T) {
+	m := &kubeGenericRuntimeManager{seccompProfileRoot: "/test/seccomp"}
+	for _, tc := range []struct {
+		kind v1.SeccompProfileType
+		want runtimeapi.SecurityProfile_ProfileType
+	}{
+		{v1.SeccompProfileTypeRuntimeDefault, runtimeapi.SecurityProfile_RuntimeDefault},
+		{v1.SeccompProfileTypeLocalhost, runtimeapi.SecurityProfile_Localhost},
+		{v1.SeccompProfileTypeUnconfined, runtimeapi.SecurityProfile_Unconfined},
+	} {
+		for _, source := range []string{"pod", "container"} {
+			t.Run(string(tc.kind)+"/"+source, func(t *testing.T) {
+				local := "custom.json"
+				profile := &v1.SeccompProfile{Type: tc.kind}
+				if tc.kind == v1.SeccompProfileTypeLocalhost {
+					profile.LocalhostProfile = &local
+				}
+				pod := &v1.PodSecurityContext{}
+				container := &v1.SecurityContext{}
+				if source == "pod" {
+					pod.SeccompProfile = profile
+				} else {
+					container.SeccompProfile = profile
+				}
+				got, err := m.getSeccompProfile(nil, "test", pod, container, false)
+				if err != nil {
+					t.Fatal(err)
+				}
+				if got.ProfileType != tc.want {
+					t.Fatalf("profile was changed: got %v, want %v", got.ProfileType, tc.want)
+				}
+				if tc.kind == v1.SeccompProfileTypeLocalhost && got.LocalhostRef != filepath.Join(m.seccompProfileRoot, local) {
+					t.Fatalf("localhost reference changed: %q", got.LocalhostRef)
+				}
+			})
+		}
+	}
+	for _, fallback := range []bool{false, true} {
+		got, err := m.getSeccompProfile(nil, "test", nil, nil, fallback)
+		if err != nil {
+			t.Fatal(err)
+		}
+		want := runtimeapi.SecurityProfile_Unconfined
+		if fallback {
+			want = runtimeapi.SecurityProfile_RuntimeDefault
+		}
+		if got.ProfileType != want {
+			t.Fatalf("fallback=%v: got %v, want %v", fallback, got.ProfileType, want)
+		}
+	}
+}
