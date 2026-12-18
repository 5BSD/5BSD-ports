diff --git a/pkg/common/peertracker/uds_bsd.go b/pkg/common/peertracker/uds_bsd.go
index dc4f8d4..343c183 100644
--- a/pkg/common/peertracker/uds_bsd.go
+++ b/pkg/common/peertracker/uds_bsd.go
@@ -1,4 +1,4 @@
-//go:build darwin || freebsd || netbsd || openbsd
+//go:build darwin || netbsd || openbsd
 
 package peertracker
 
