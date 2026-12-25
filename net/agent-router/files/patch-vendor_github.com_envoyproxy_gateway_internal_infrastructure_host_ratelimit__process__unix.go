--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_unix.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_unix.go
@@ -0,0 +1,17 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+//go:build unix && !linux && !freebsd
+
+package host
+
+import "syscall"
+
+// rateLimitSysProcAttr gives the service its own process group, so an interrupt
+// from a terminal reaches only Envoy Gateway, which then stops the service in
+// order. These systems have no parent-death signal.
+func rateLimitSysProcAttr() *syscall.SysProcAttr {
+	return &syscall.SysProcAttr{Setpgid: true}
+}
