--- internal/config/apparmor/apparmor_test.go.orig
+++ internal/config/apparmor/apparmor_test.go
@@ -1,3 +1,5 @@
+//go:build linux
+
 package apparmor_test
 
 import (
