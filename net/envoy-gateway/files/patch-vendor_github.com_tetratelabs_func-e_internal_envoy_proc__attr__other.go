--- vendor/github.com/tetratelabs/func-e/internal/envoy/proc_attr_other.go.orig
+++ vendor/github.com/tetratelabs/func-e/internal/envoy/proc_attr_other.go
@@ -1,6 +1,6 @@
 // Copyright func-e contributors
 // SPDX-License-Identifier: Apache-2.0
-//go:build !linux
+//go:build !linux && !freebsd
 
 package envoy
 
