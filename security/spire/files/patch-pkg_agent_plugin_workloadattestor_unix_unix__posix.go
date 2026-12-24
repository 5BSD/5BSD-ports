--- pkg/agent/plugin/workloadattestor/unix/unix_posix.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/agent/plugin/workloadattestor/unix/unix_posix.go
@@ -90,6 +90,10 @@ type Configuration struct {
 type Configuration struct {
 	DiscoverWorkloadPath bool  `hcl:"discover_workload_path"`
 	WorkloadSizeLimit    int64 `hcl:"workload_size_limit"`
+
+	// JailedCallers is FreeBSD only: what to do with a caller in another
+	// jail than the agent ("refuse", the default, or "qualify").
+	JailedCallers string `hcl:"jailed_callers"`
 }
 
 func buildConfig(coreConfig catalog.CoreConfig, hclText string, status *pluginconf.Status) *Configuration {
@@ -98,6 +102,10 @@ func buildConfig(coreConfig catalog.CoreConfig, hclTex
 		status.ReportErrorf("failed to decode configuration: %v", err)
 		return nil
 	}
+	if err := checkPlatformConfig(newConfig); err != nil {
+		status.ReportError(err.Error())
+		return nil
+	}
 
 	return newConfig
 }
@@ -120,7 +128,7 @@ func New() *Plugin {
 
 func New() *Plugin {
 	p := &Plugin{}
-	p.hooks.newProcess = func(pid int32) (processInfo, error) { p, err := process.NewProcess(pid); return PSProcessInfo{p}, err }
+	p.hooks.newProcess = newProcessInfo
 	p.hooks.lookupUserByID = user.LookupId
 	p.hooks.lookupGroupByID = user.LookupGroupId
 	return p
@@ -139,6 +147,13 @@ func (p *Plugin) Attest(_ context.Context, req *worklo
 	proc, err := p.hooks.newProcess(req.Pid)
 	if err != nil {
 		return nil, status.Errorf(codes.Internal, "failed to get process: %v", err)
+	}
+
+	// A platform may answer for the caller itself (FreeBSD jails).
+	if selectorValues, done, err := attestPlatform(proc, config); err != nil {
+		return nil, err
+	} else if done {
+		return &workloadattestorv1.AttestResponse{SelectorValues: selectorValues}, nil
 	}
 
 	var selectorValues []string
