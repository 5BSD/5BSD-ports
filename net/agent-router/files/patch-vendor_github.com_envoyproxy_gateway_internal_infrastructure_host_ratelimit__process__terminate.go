--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_terminate.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_process_terminate.go
@@ -0,0 +1,18 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+//go:build !windows
+
+package host
+
+import (
+	"os"
+	"syscall"
+)
+
+// stopRateLimitProcess asks the service to finish.
+func stopRateLimitProcess(p *os.Process) error {
+	return p.Signal(syscall.SIGTERM)
+}
