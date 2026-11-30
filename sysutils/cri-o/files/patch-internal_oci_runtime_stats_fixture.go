--- /dev/null
+++ internal/oci/runtime_stats_fixture.go
@@ -0,0 +1,10 @@
+//go:build criostats_test
+
+package oci
+
+// InstallStatsFixture is available only in explicitly tagged test builds.
+func (r *Runtime) InstallStatsFixture(id string, impl RuntimeImpl) {
+	r.runtimeImplMapMutex.Lock()
+	defer r.runtimeImplMapMutex.Unlock()
+	r.runtimeImplMap[id] = impl
+}
