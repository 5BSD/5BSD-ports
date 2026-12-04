--- internal/config/apparmor/apparmor_unsupported.go.orig
+++ internal/config/apparmor/apparmor_unsupported.go
@@ -1,4 +1,4 @@
-//go:build !linux
+//go:build !linux && !freebsd
 
 package apparmor
 
