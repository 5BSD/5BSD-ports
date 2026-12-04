--- server/inspect_test.go.orig
+++ server/inspect_test.go
@@ -16,8 +16,6 @@
 	"github.com/cri-o/cri-o/pkg/config"
 )
 
-const systemdCgroupManager = "systemd"
-
 func TestGetInfo(t *testing.T) {
 	c, err := config.DefaultConfig()
 	if err != nil {
@@ -26,13 +24,13 @@
 
 	c.Storage = "afoobarstorage"
 	c.Root = "afoobarroot"
-	c.CgroupManagerName = systemdCgroupManager
+	expectedCgroupDriver := c.CgroupManagerName
 	c.APIConfig = config.APIConfig{}
 	s := &Server{config: *c}
 
 	ci := s.getInfo()
-	if ci.CgroupDriver != systemdCgroupManager {
-		t.Fatalf("expected 'systemd', got %q", ci.CgroupDriver)
+	if ci.CgroupDriver != expectedCgroupDriver {
+		t.Fatalf("expected cgroup driver %q, got %q", expectedCgroupDriver, ci.CgroupDriver)
 	}
 
 	if ci.StorageDriver != "afoobarstorage" {
