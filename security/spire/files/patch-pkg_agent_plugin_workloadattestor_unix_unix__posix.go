--- pkg/agent/plugin/workloadattestor/unix/unix_posix.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/agent/plugin/workloadattestor/unix/unix_posix.go
@@ -98,6 +98,10 @@ func buildConfig(coreConfig catalog.CoreConfig, hclTex
 		status.ReportErrorf("failed to decode configuration: %v", err)
 		return nil
 	}
+	if err := checkPlatformConfig(newConfig); err != nil {
+		status.ReportError(err.Error())
+		return nil
+	}
 
 	return newConfig
 }
@@ -120,7 +124,7 @@ func New() *Plugin {
 
 func New() *Plugin {
 	p := &Plugin{}
-	p.hooks.newProcess = func(pid int32) (processInfo, error) { p, err := process.NewProcess(pid); return PSProcessInfo{p}, err }
+	p.hooks.newProcess = newProcessInfo
 	p.hooks.lookupUserByID = user.LookupId
 	p.hooks.lookupGroupByID = user.LookupGroupId
 	return p
