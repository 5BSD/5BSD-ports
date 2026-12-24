--- pkg/config/reload.go.orig
+++ pkg/config/reload.go
@@ -308,6 +308,9 @@
 
 // ReloadRuntimes reloads the runtimes configuration if changed.
 func (c *Config) ReloadRuntimes(newConfig *Config) error {
+	if (hasRequiredImageOS(c.Runtimes) || hasRequiredImageOS(newConfig.Runtimes)) && (!RuntimesEqual(c.Runtimes, newConfig.Runtimes) || c.DefaultRuntime != newConfig.DefaultRuntime) {
+		return fmt.Errorf("runtime changes with required_image_os require daemon restart and sandbox policy revalidation")
+	}
 	var updated bool
 
 	if !RuntimesEqual(c.Runtimes, newConfig.Runtimes) {
