--- /dev/null
+++ server/container_security_freebsd_test.go
@@ -0,0 +1,126 @@
+package server
+
+import (
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"testing"
+)
+
+func TestPlatformSecurityProfiles(t *testing.T) {
+	for _, name := range []string{"seccomp", "apparmor"} {
+		t.Run(name, func(t *testing.T) {
+			cases := []struct {
+				name    string
+				profile *types.SecurityProfile
+				legacy  string
+				reject  bool
+			}{
+				{"omitted", nil, "", false},
+				{"unconfined", &types.SecurityProfile{ProfileType: types.SecurityProfile_Unconfined}, "", false},
+				{"runtime-default", &types.SecurityProfile{ProfileType: types.SecurityProfile_RuntimeDefault}, "", true},
+				{"localhost", &types.SecurityProfile{ProfileType: types.SecurityProfile_Localhost, LocalhostRef: "test-profile"}, "", true},
+				{"unknown-type", &types.SecurityProfile{ProfileType: types.SecurityProfile_ProfileType(99)}, "", true},
+				{"invalid-unconfined-reference", &types.SecurityProfile{ProfileType: types.SecurityProfile_Unconfined, LocalhostRef: "test-profile"}, "", true},
+				{"legacy-unconfined", nil, "unconfined", false},
+				{"legacy-default", nil, "runtime/default", true},
+				{"legacy-localhost", nil, "localhost/test-profile", true},
+				{"legacy-unknown", nil, "invalid", true},
+				{"conflicting-legacy", &types.SecurityProfile{ProfileType: types.SecurityProfile_Unconfined}, "localhost/test-profile", true},
+			}
+			for _, tc := range cases {
+				t.Run(tc.name, func(t *testing.T) {
+					sc := &types.LinuxContainerSecurityContext{}
+					if name == "seccomp" {
+						sc.Seccomp, sc.SeccompProfilePath = tc.profile, tc.legacy
+					} else {
+						sc.Apparmor, sc.ApparmorProfile = tc.profile, tc.legacy
+					}
+					config := &types.ContainerConfig{Linux: &types.LinuxContainerConfig{SecurityContext: sc}}
+					if err := validatePlatformSecurityContext(config); (err != nil) != tc.reject {
+						t.Fatalf("error = %v, want rejection %v", err, tc.reject)
+					}
+					// Privilege must not silently turn an unsupported explicit request into success.
+					sc.Privileged = true
+					if err := validatePlatformSecurityContext(config); (err != nil) != tc.reject {
+						t.Fatalf("privileged error = %v, want rejection %v", err, tc.reject)
+					}
+				})
+			}
+		})
+	}
+	for _, config := range []*types.ContainerConfig{nil, {}, {Linux: &types.LinuxContainerConfig{}}} {
+		if err := validatePlatformSecurityContext(config); err != nil {
+			t.Fatal(err)
+		}
+	}
+}
+
+func TestPlatformSandboxSecurityProfiles(t *testing.T) {
+	for _, name := range []string{"seccomp", "apparmor"} {
+		for _, tc := range []struct {
+			name    string
+			profile *types.SecurityProfile
+			reject  bool
+		}{
+			{"omitted", nil, false},
+			{"unconfined", &types.SecurityProfile{ProfileType: types.SecurityProfile_Unconfined}, false},
+			{"default", &types.SecurityProfile{ProfileType: types.SecurityProfile_RuntimeDefault}, true},
+			{"localhost", &types.SecurityProfile{ProfileType: types.SecurityProfile_Localhost, LocalhostRef: "test-profile"}, true},
+			{"unknown", &types.SecurityProfile{ProfileType: types.SecurityProfile_ProfileType(99)}, true},
+			{"invalid-reference", &types.SecurityProfile{ProfileType: types.SecurityProfile_Unconfined, LocalhostRef: "test-profile"}, true},
+		} {
+			t.Run(name+"/"+tc.name, func(t *testing.T) {
+				sc := &types.LinuxSandboxSecurityContext{}
+				if name == "seccomp" {
+					sc.Seccomp = tc.profile
+				} else {
+					sc.Apparmor = tc.profile
+				}
+				config := &types.PodSandboxConfig{Linux: &types.LinuxPodSandboxConfig{SecurityContext: sc}}
+				for _, privileged := range []bool{false, true} {
+					sc.Privileged = privileged
+					if err := validatePlatformSandboxSecurityContext(config); (err != nil) != tc.reject {
+						t.Fatalf("privileged=%v error=%v, want rejection %v", privileged, err, tc.reject)
+					}
+				}
+			})
+		}
+	}
+	for _, legacy := range []string{"", "unconfined", "runtime/default", "localhost/test-profile", "invalid"} {
+		config := &types.PodSandboxConfig{Linux: &types.LinuxPodSandboxConfig{SecurityContext: &types.LinuxSandboxSecurityContext{SeccompProfilePath: legacy}}}
+		reject := legacy != "" && legacy != "unconfined"
+		if err := validatePlatformSandboxSecurityContext(config); (err != nil) != reject {
+			t.Fatalf("legacy=%q error=%v, want rejection %v", legacy, err, reject)
+		}
+	}
+	for _, config := range []*types.PodSandboxConfig{nil, {}, {Linux: &types.LinuxPodSandboxConfig{}}} {
+		if err := validatePlatformSandboxSecurityContext(config); err != nil {
+			t.Fatal(err)
+		}
+	}
+}
+
+func TestPlatformRejectsSELinuxLabels(t *testing.T) {
+	for _, tc := range []struct {
+		name    string
+		options *types.SELinuxOption
+		reject  bool
+	}{
+		{"omitted", nil, false},
+		{"empty", &types.SELinuxOption{}, false},
+		{"user", &types.SELinuxOption{User: "system_u"}, true},
+		{"role", &types.SELinuxOption{Role: "system_r"}, true},
+		{"type", &types.SELinuxOption{Type: "container_t"}, true},
+		{"level", &types.SELinuxOption{Level: "s0"}, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			container := &types.ContainerConfig{Linux: &types.LinuxContainerConfig{SecurityContext: &types.LinuxContainerSecurityContext{SelinuxOptions: tc.options}}}
+			if err := validatePlatformSecurityContext(container); (err != nil) != tc.reject {
+				t.Fatalf("container error=%v, want reject=%v", err, tc.reject)
+			}
+			sandbox := &types.PodSandboxConfig{Linux: &types.LinuxPodSandboxConfig{SecurityContext: &types.LinuxSandboxSecurityContext{SelinuxOptions: tc.options}}}
+			if err := validatePlatformSandboxSecurityContext(sandbox); (err != nil) != tc.reject {
+				t.Fatalf("sandbox error=%v, want reject=%v", err, tc.reject)
+			}
+		})
+	}
+}
