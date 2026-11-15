--- ocijail/delete.cpp.orig
+++ ocijail/delete.cpp
@@ -85,7 +85,8 @@
         unmount_volumes(app_, state, root_path, state["config"]["mounts"]);
     }
     if (root_readonly) {
-        if (::unmount(root_path.c_str(), MNT_FORCE) > 0) {
+        require_unmounted_tree(root_path, true);
+        if (::unmount(root_path.c_str(), MNT_FORCE) < 0) {
             throw std::system_error{errno,
                                     std::system_category(),
                                     "unmounting " + root_path.native()};
