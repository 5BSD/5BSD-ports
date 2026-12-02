--- /dev/null
+++ pkg/config/default_capabilities_freebsd_test.go
@@ -0,0 +1,15 @@
+//go:build freebsd
+
+package config
+
+import (
+	"testing"
+
+	"github.com/cri-o/cri-o/internal/config/cgmgr"
+)
+
+func TestFreeBSDDefaultRuntimeCapabilitiesAreEmpty(t *testing.T) {
+	if got := DefaultRuntimeConfig(cgmgr.New()).DefaultCapabilities; len(got) != 0 {
+		t.Fatalf("FreeBSD default capabilities = %v, want none (Linuxulator does not enforce Linux capability sets)", got)
+	}
+}
