--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_windows.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_windows.go
@@ -0,0 +1,16 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package host
+
+import (
+	"os"
+	"syscall"
+)
+
+func rateLimitSysProcAttr() *syscall.SysProcAttr { return nil }
+
+// stopRateLimitProcess ends the service: Windows has no SIGTERM to send.
+func stopRateLimitProcess(p *os.Process) error { return p.Kill() }
