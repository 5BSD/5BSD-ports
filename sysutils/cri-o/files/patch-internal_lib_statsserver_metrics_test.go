--- internal/lib/statsserver/metrics_test.go.orig
+++ internal/lib/statsserver/metrics_test.go
@@ -1,3 +1,5 @@
+//go:build linux
+
 package statsserver
 
 import (
