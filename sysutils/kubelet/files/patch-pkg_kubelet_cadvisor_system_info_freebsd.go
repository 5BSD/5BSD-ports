--- pkg/kubelet/cadvisor/system_info_freebsd.go.orig
+++ pkg/kubelet/cadvisor/system_info_freebsd.go
@@ -0,0 +1,88 @@
+//go:build freebsd
+
+// Copyright 2026 The Kubernetes Authors.
+// SPDX-License-Identifier: Apache-2.0
+
+package cadvisor
+
+import (
+	"fmt"
+	"strings"
+)
+
+// Use the kernel's identifier, which survives kubelet restarts and clock
+// adjustments but changes on reboot. Do not synthesize one from wall time.
+func freeBSDBootID(readRaw func(string) ([]byte, error)) (string, error) {
+	data, err := readRaw("kern.boot_id")
+	if err != nil {
+		return "", fmt.Errorf("read kern.boot_id: %w", err)
+	}
+	if len(data) != 16 {
+		return "", fmt.Errorf("kern.boot_id returned %d bytes, expected 16", len(data))
+	}
+	return fmt.Sprintf("%x-%x-%x-%x-%x", data[:4], data[4:6], data[6:8], data[8:10], data[10:]), nil
+}
+
+func freeBSDVersion(readSysctl func(string) (string, error), readFile func(string) ([]byte, error)) (string, string, error) {
+	release, err := readSysctl("kern.osrelease")
+	if err != nil {
+		return "", "", fmt.Errorf("read kern.osrelease: %w", err)
+	}
+	release = strings.TrimSpace(release)
+	if release == "" {
+		return "", "", fmt.Errorf("kern.osrelease is empty")
+	}
+	for _, path := range []string{"/etc/os-release", "/usr/lib/os-release"} {
+		data, err := readFile(path)
+		if err == nil {
+			if name := osReleasePrettyName(string(data)); name != "" {
+				return release, name, nil
+			}
+		}
+	}
+	// Stock FreeBSD installations need not provide os-release metadata.
+	return release, "FreeBSD " + release, nil
+}
+
+// os-release uses shell quoting, but must never be sourced or expanded.
+func osReleasePrettyName(data string) string {
+	var result string
+	for _, line := range strings.Split(data, "\n") {
+		key, value, ok := strings.Cut(strings.TrimSpace(line), "=")
+		if !ok || key != "PRETTY_NAME" {
+			continue
+		}
+		value = strings.TrimSpace(value)
+		quote := byte(0)
+		if len(value) > 0 && (value[0] == '\'' || value[0] == '"') {
+			quote = value[0]
+			if len(value) < 2 || value[len(value)-1] != quote {
+				return ""
+			}
+			value = value[1 : len(value)-1]
+		}
+		var name strings.Builder
+		for i := 0; i < len(value); i++ {
+			c := value[i]
+			if c == 0 || c == quote || (quote == 0 && (c == '\'' || c == '"' || c == ' ' || c == '\t')) {
+				return ""
+			}
+			if c == '\\' && quote != '\'' {
+				if i+1 == len(value) {
+					return ""
+				}
+				next := value[i+1]
+				if next == 0 {
+					return ""
+				}
+				if quote == 0 || next == '\\' || next == '"' || next == '$' || next == '`' {
+					i++
+					c = next
+				}
+			}
+			name.WriteByte(c)
+		}
+		result = name.String()
+	}
+	return result
+}
