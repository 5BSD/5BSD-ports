--- pkg/common/peertracker/info.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/common/peertracker/info.go
@@ -13,6 +13,11 @@ type CallerInfo struct {
 	PID  int32
 	UID  uint32
 	GID  uint32
+
+	// groups holds the caller's effective GID followed by its
+	// supplementary groups, where the platform's peer credentials
+	// report them (FreeBSD LOCAL_PEERCRED: at most XU_NGROUPS = 16).
+	groups []uint32
 }
 
 type AuthInfo struct {
