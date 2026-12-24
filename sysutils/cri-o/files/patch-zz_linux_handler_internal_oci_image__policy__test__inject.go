--- /dev/null
+++ internal/oci/image_policy_test_inject.go
@@ -0,0 +1,11 @@
+//go:build test
+
+package oci
+
+// SetImagePolicyTestRuntime installs the existing RuntimeImpl mock at the real
+// dispatch boundary. This is compiled only for the upstream test build.
+func (r *Runtime) SetImagePolicyTestRuntime(c *Container, impl RuntimeImpl) {
+	r.runtimeImplMapMutex.Lock()
+	defer r.runtimeImplMapMutex.Unlock()
+	r.runtimeImplMap[c.ID()] = impl
+}
