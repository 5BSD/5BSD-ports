--- ocijail/create.cpp.orig
+++ ocijail/create.cpp
@@ -101,6 +101,8 @@
         throw std::runtime_error{"container " + id_ + " exists"};
     }
 
+    // Resolve before chdir: callers may supply a relative bundle path.
+    bundle_path_ = fs::canonical(bundle_path_);
     if (chdir(bundle_path_.c_str()) < 0) {
         throw std::system_error{
             errno,
@@ -155,6 +157,10 @@
         ss << "root directory " << root_path << " must be a directory";
         throw std::runtime_error{ss.str()};
     }
+
+    // Persist an absolute root so delete resolves mounts independently of
+    // its working directory. OCI root.path is relative to the bundle.
+    root_path = fs::canonical(root_path);
 
     // Validate mounts if present
     auto& config_mounts = config["mounts"];
@@ -414,34 +420,60 @@
 
     // Create the state here in case we have a readonly root
     auto lk = state.create();
-
-    // Mount filesystems if requested and record unmount actions in the
-    // state.
-    //
-    // If rootfs needs to be remounted read-only, we make two passes. The first
-    // prepares mount points and the second completes the mounts in our
-    // read-only alias.
     state["root_readonly"] = false;
-    if (root_readonly) {
+    try {
         if (config_mounts.is_array()) {
-            mount_volumes(app_, state, root_path, true, config_mounts);
-        }
-        fs::create_directory(readonly_root_path);
-        std::vector<std::tuple<std::string, std::string>> mount_opts;
-        mount_opts.emplace_back("fstype", "nullfs");
-        mount_opts.emplace_back("fspath", readonly_root_path);
-        mount_opts.emplace_back("target", root_path);
-        if (do_mount(mount_opts, MNT_RDONLY) < 0) {
-            throw std::system_error(errno,
-                                    std::system_category(),
-                                    "mounting " + readonly_root_path.native());
-        }
-        root_path = readonly_root_path;
-        state["root_readonly"] = true;
-        state["readonly_root_path"] = readonly_root_path;
-    }
-    if (config_mounts.is_array()) {
-        mount_volumes(app_, state, root_path, false, config_mounts);
+            prepare_devfs_file_mounts(app_, state, root_path, config_mounts);
+            state["config"] = config;
+        }
+
+        // Mount filesystems if requested and record unmount actions in the
+        // state.
+        //
+        // If rootfs needs to be remounted read-only, we make two passes. The first
+        // prepares mount points and the second completes the mounts in our
+        // read-only alias.
+        if (root_readonly) {
+            if (config_mounts.is_array()) {
+                mount_volumes(app_, state, root_path, true, config_mounts);
+            }
+            fs::create_directory(readonly_root_path);
+            std::vector<std::tuple<std::string, std::string>> mount_opts;
+            mount_opts.emplace_back("fstype", "nullfs");
+            mount_opts.emplace_back("fspath", readonly_root_path);
+            mount_opts.emplace_back("target", root_path);
+            if (do_mount(mount_opts, MNT_RDONLY) < 0) {
+                throw std::system_error(errno,
+                                        std::system_category(),
+                                        "mounting " + readonly_root_path.native());
+            }
+            root_path = readonly_root_path;
+            state["root_readonly"] = true;
+            state["readonly_root_path"] = readonly_root_path;
+        }
+        if (config_mounts.is_array()) {
+            mount_volumes(app_, state, root_path, false, config_mounts);
+        }
+    } catch (...) {
+        // mount_volumes rolls back its partial mount list. Remove the root
+        // alias only after confirming it has no surviving child mounts.
+        try {
+            if (state["root_readonly"].get<bool>()) {
+                require_unmounted_tree(root_path, true);
+                if (::unmount(root_path.c_str(), MNT_FORCE) < 0) {
+                    throw std::system_error{errno, std::system_category(),
+                                            "unmounting " + root_path.native()};
+                }
+            }
+            if (config_mounts.is_array()) {
+                unmount_volumes(app_, state, state["root_path"], config_mounts, 0);
+            }
+            state.remove_all();
+        } catch (const std::exception& cleanup_error) {
+            app_.log() << "mount setup cleanup incomplete; preserving state: "
+                       << cleanup_error.what();
+        }
+        throw;
     }
 
     // Create the jail for our container. If we have a parent, attach
@@ -513,7 +545,8 @@
                 unmount_volumes(app_, state, root_path, config_mounts);
             }
             if (root_readonly) {
-                if (::unmount(root_path.c_str(), MNT_FORCE) > 0) {
+                require_unmounted_tree(root_path, true);
+                if (::unmount(root_path.c_str(), MNT_FORCE) < 0) {
                     throw std::system_error{errno,
                                             std::system_category(),
                                             "unmounting " + root_path.native()};
