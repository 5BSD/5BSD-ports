--- server/container_create_freebsd.go.orig
+++ server/container_create_freebsd.go
@@ -80,6 +80,14 @@
 		mountSet[filepath.Clean(m.ContainerPath)] = struct{}{}
 	}
 	defaultMounts := specgen.Mounts()
+	// Linux images need the compatibility filesystems, not the host's procfs.
+	// Add these before CRI mount filtering so explicit workload mounts win.
+	if ctrInfo.Config != nil && ctrInfo.Config.OS == "linux" {
+		defaultMounts = append(defaultMounts,
+			rspec.Mount{Destination: "/proc", Type: "linprocfs", Source: "linprocfs", Options: []string{"nosuid", "noexec"}},
+			rspec.Mount{Destination: "/sys", Type: "linsysfs", Source: "linsysfs", Options: []string{"ro", "nosuid", "noexec"}},
+		)
+	}
 	specgen.ClearMounts()
 	for _, m := range defaultMounts {
 		dst := filepath.Clean(m.Destination)
