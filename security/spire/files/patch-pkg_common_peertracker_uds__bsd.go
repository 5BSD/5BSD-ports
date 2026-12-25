--- pkg/common/peertracker/uds_bsd.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/common/peertracker/uds_bsd.go
@@ -1,4 +1,4 @@
-//go:build darwin || freebsd || netbsd || openbsd
+//go:build darwin || netbsd || openbsd
 
 package peertracker
 
