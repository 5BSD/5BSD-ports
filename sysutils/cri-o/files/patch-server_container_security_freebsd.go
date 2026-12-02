--- /dev/null
+++ server/container_security_freebsd.go
@@ -0,0 +1,49 @@
+package server
+
+import (
+	"fmt"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// Validate the caller's request before defaults are synthesized or unsupported
+// profiles are discarded. Jails do not implement seccomp or AppArmor profiles.
+func validatePlatformSecurityContext(config *types.ContainerConfig) error {
+	sc := config.GetLinux().GetSecurityContext()
+	if hasFreeBSDSELinuxLabel(sc.GetSelinuxOptions()) {
+		return fmt.Errorf("SELinux labeling is unsupported on FreeBSD")
+	}
+	return validateFreeBSDSecurityProfiles(sc.GetSeccomp(), sc.GetApparmor(), sc.GetSeccompProfilePath(), sc.GetApparmorProfile())
+}
+
+func validatePlatformSandboxSecurityContext(config *types.PodSandboxConfig) error {
+	sc := config.GetLinux().GetSecurityContext()
+	if hasFreeBSDSELinuxLabel(sc.GetSelinuxOptions()) {
+		return fmt.Errorf("SELinux labeling is unsupported on FreeBSD")
+	}
+	return validateFreeBSDSecurityProfiles(sc.GetSeccomp(), sc.GetApparmor(), sc.GetSeccompProfilePath(), "")
+}
+
+func hasFreeBSDSELinuxLabel(options *types.SELinuxOption) bool {
+	return options != nil && (options.GetUser() != "" || options.GetRole() != "" || options.GetType() != "" || options.GetLevel() != "")
+}
+
+func validateFreeBSDSecurityProfiles(seccomp, apparmor *types.SecurityProfile, legacySeccomp, legacyApparmor string) error {
+	for _, request := range []struct {
+		name    string
+		profile *types.SecurityProfile
+		legacy  string
+	}{
+		{"seccomp", seccomp, legacySeccomp},
+		{"AppArmor", apparmor, legacyApparmor},
+	} {
+		if request.profile != nil {
+			if request.profile.ProfileType != types.SecurityProfile_Unconfined || request.profile.LocalhostRef != "" {
+				return fmt.Errorf("%s profile is not supported by the FreeBSD runtime", request.name)
+			}
+		}
+		if request.legacy != "" && request.legacy != "unconfined" {
+			return fmt.Errorf("%s profile is not supported by the FreeBSD runtime", request.name)
+		}
+	}
+	return nil
+}
