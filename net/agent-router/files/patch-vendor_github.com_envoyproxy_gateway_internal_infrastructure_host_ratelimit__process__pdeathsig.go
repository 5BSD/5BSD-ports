--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_pdeathsig.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_pdeathsig.go
@@ -0,0 +1,18 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+//go:build linux || freebsd
+
+package host
+
+import "syscall"
+
+// rateLimitSysProcAttr makes the kernel kill the service when this process
+// exits without having stopped it. The service gets its own process group, so
+// an interrupt from a terminal reaches only Envoy Gateway, which then stops the
+// service in order.
+func rateLimitSysProcAttr() *syscall.SysProcAttr {
+	return &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL, Setpgid: true}
+}
