--- ocijail/mount.h.orig
+++ ocijail/mount.h
@@ -9,9 +9,20 @@
 
 class runtime_state;
 
+// Refuse cleanup while a mount targets or is backed by this directory tree.
+// allow_root_mount is for checking children before unmounting a root alias.
+void require_unmounted_tree(const std::filesystem::path& path,
+                            bool allow_root_mount = false);
+
 int do_mount(
     const std::vector<std::tuple<std::string, std::string>>& mount_opts,
     int mount_flags);
+
+// Rewrite file mounts under devfs before preparing read-only root aliases.
+void prepare_devfs_file_mounts(main_app& app,
+                              runtime_state& state,
+                              const std::filesystem::path& root_path,
+                              nlohmann::json& mounts);
 
 void mount_volumes(main_app& app,
                    runtime_state& state,
