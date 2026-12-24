--- internal/config/cgmgr/cgmgr_test.go.orig
+++ internal/config/cgmgr/cgmgr_test.go
@@ -1,3 +1,5 @@
+//go:build linux
+
 package cgmgr_test
 
 import (
