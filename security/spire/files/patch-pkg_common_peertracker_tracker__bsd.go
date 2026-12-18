diff --git a/pkg/common/peertracker/tracker_bsd.go b/pkg/common/peertracker/tracker_bsd.go
index 0fa6dc2..804f9d7 100644
--- a/pkg/common/peertracker/tracker_bsd.go
+++ b/pkg/common/peertracker/tracker_bsd.go
@@ -1,4 +1,4 @@
-//go:build darwin || freebsd || netbsd || openbsd
+//go:build darwin || netbsd || openbsd
 
 package peertracker
 
