--- internal/config/cgmgr/cgmgr_freebsd.go.orig
+++ internal/config/cgmgr/cgmgr_freebsd.go
@@ -50,7 +50,11 @@ func MoveProcessToContainerCgroup(containerPid, commandPid int) error {
 // VerifyMemoryIsEnough verifies that the cgroup memory limit is above a specified minimum memory limit.
 func VerifyMemoryIsEnough(memoryLimit, containerMinMemory int64) error {
-	return nil
+	if memoryLimit != 0 && memoryLimit < containerMinMemory {
+		return fmt.Errorf("set memory limit %d too low; should be at least %d bytes", memoryLimit, containerMinMemory)
+	}
+
+	return nil
 }
