--- vendor/github.com/tetratelabs/func-e/internal/envoy/proc_attr_freebsd.go.orig
+++ vendor/github.com/tetratelabs/func-e/internal/envoy/proc_attr_freebsd.go
@@ -0,0 +1,14 @@
+// Copyright func-e contributors
+// SPDX-License-Identifier: Apache-2.0
+
+package envoy
+
+import "syscall"
+
+// processGroupAttr sets SysProcAttr.Pdeathsig to syscall.SIGKILL, as on
+// Linux, so that Envoy is not orphaned if func-e's process is killed.  FreeBSD
+// provides it with procctl(2) PROC_PDEATHSIG_CTL, which Go's fork code arms
+// in the child before exec and which fires when the parent process exits.
+func processGroupAttr() *syscall.SysProcAttr {
+	return &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL}
+}
