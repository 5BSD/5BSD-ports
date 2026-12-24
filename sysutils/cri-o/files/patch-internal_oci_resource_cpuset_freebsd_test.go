--- /dev/null
+++ internal/oci/resource_cpuset_freebsd_test.go
@@ -0,0 +1,28 @@
+//go:build freebsd && cgo
+
+package oci
+
+import (
+	"os"
+	"testing"
+)
+
+func TestJailCPUSetRejectsInvalidIdentity(t *testing.T) {
+	for _, pid := range []int{-1, 0} {
+		if _, err := jailCPUSetForProcess(pid, ""); err == nil {
+			t.Fatalf("accepted invalid PID %d", pid)
+		}
+	}
+	identity, err := readJailProcessIdentity(os.Getpid())
+	if err != nil {
+		t.Fatal(err)
+	}
+	if _, err := jailCPUSetForProcess(os.Getpid(), identity.start+"-stale"); err == nil {
+		t.Fatal("accepted stale process identity")
+	}
+	if identity.jid == 0 {
+		if _, err := jailCPUSetForProcess(os.Getpid(), identity.start); err == nil {
+			t.Fatal("accepted a host process as a jailed container")
+		}
+	}
+}
