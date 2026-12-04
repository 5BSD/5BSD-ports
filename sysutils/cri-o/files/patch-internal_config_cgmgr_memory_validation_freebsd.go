--- internal/config/cgmgr/cgmgr_freebsd.go
+++ internal/config/cgmgr/cgmgr_freebsd.go
@@ -51,6 +51,10 @@
 
 // VerifyMemoryIsEnough verifies that the cgroup memory limit is above a specified minimum memory limit.
 func VerifyMemoryIsEnough(memoryLimit, containerMinMemory int64) error {
+	if memoryLimit != 0 && memoryLimit < containerMinMemory {
+		return fmt.Errorf("set memory limit %d too low; should be at least %d bytes", memoryLimit, containerMinMemory)
+	}
+
 	return nil
 }
 
