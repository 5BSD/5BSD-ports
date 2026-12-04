--- pkg/kubelet/cadvisor/system_info_freebsd_integration_test.go.orig
+++ pkg/kubelet/cadvisor/system_info_freebsd_integration_test.go
@@ -0,0 +1,51 @@
+//go:build freebsd
+
+// Copyright 2026 The Kubernetes Authors.
+// SPDX-License-Identifier: Apache-2.0
+
+package cadvisor
+
+import (
+	"bytes"
+	"encoding/hex"
+	"strings"
+	"testing"
+
+	"golang.org/x/sys/unix"
+)
+
+// Exercise the adapter methods used by the node-status setters, not only
+// the injected-reader helpers. Run on a native 5BSD host or guest.
+func TestFreeBSDNodeMetadataFromKernel(t *testing.T) {
+	cc := &cadvisorClient{}
+	version, err := cc.VersionInfo()
+	if err != nil {
+		t.Fatal(err)
+	}
+	release, err := unix.Sysctl("kern.osrelease")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if version.KernelVersion != strings.TrimSpace(release) || version.ContainerOsVersion == "" {
+		t.Fatalf("invalid version metadata: %+v; kernel reports %q", version, release)
+	}
+	machine, err := cc.MachineInfo()
+	if err != nil {
+		t.Fatal(err)
+	}
+	if machine.NumCores <= 0 || machine.MemoryCapacity == 0 {
+		t.Fatalf("invalid capacity after metadata collection: %+v", machine)
+	}
+	raw, err := unix.SysctlRaw("kern.boot_id")
+	if err != nil {
+		t.Fatal(err)
+	}
+	decoded, err := hex.DecodeString(strings.ReplaceAll(machine.BootID, "-", ""))
+	if err != nil || len(decoded) != 16 || !bytes.Equal(decoded, raw) {
+		t.Fatalf("boot identity %q does not preserve the kernel identifier: %v", machine.BootID, err)
+	}
+	again, err := cc.MachineInfo()
+	if err != nil || again.BootID != machine.BootID {
+		t.Fatalf("boot identity changed without reboot: %q, %v", machine.BootID, err)
+	}
+}
