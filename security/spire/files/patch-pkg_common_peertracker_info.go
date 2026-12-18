diff --git a/pkg/common/peertracker/info.go b/pkg/common/peertracker/info.go
index b446146..0636aee 100644
--- a/pkg/common/peertracker/info.go
+++ b/pkg/common/peertracker/info.go
@@ -13,6 +13,11 @@ type CallerInfo struct {
 	PID  int32
 	UID  uint32
 	GID  uint32
+
+	// Filled only by a kernel-authenticated 5BSD peer-token transport.
+	// Opaque and private: callers cannot supply it as proof of identity.
+	peerToken      [8]uint64
+	peerTokenValid bool
 }
 
 type AuthInfo struct {
