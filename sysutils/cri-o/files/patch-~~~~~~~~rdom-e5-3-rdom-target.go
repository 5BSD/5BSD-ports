--- /dev/null
+++ internal/oci/rdom_target_freebsd.go
@@ -0,0 +1,32 @@
+//go:build freebsd
+
+package oci
+
+import "github.com/cri-o/cri-o/pkg/config"
+
+// rdomTarget is the runtime that answers `ocijail resources` for a container:
+// the executable it was created with and its handler's runtime root.
+type rdomTarget struct {
+	path string
+	root string
+}
+
+// rdomTarget resolves the runtime of a container for the resource readback
+// (E5-3 review 1 L7 and M1).  The path is the container's platform runtime
+// path when it has one, else its handler's runtime_path: the container's own
+// field is empty for every container without a platform override, and reading
+// it alone skipped the readback for all of them.  The root is the handler's
+// runtime_root (default config.DefaultRuntimeRoot), as for create and the
+// sweep; `ocijail resources` without it read only the default root.
+func (r *Runtime) rdomTarget(c *Container) rdomTarget {
+	t := rdomTarget{path: c.runtimePath, root: config.DefaultRuntimeRoot}
+	if rh, err := r.getRuntimeHandler(c.runtimeHandler); err == nil && rh != nil {
+		if t.path == "" {
+			t.path = rh.RuntimePath
+		}
+		if rh.RuntimeRoot != "" {
+			t.root = rh.RuntimeRoot
+		}
+	}
+	return t
+}
