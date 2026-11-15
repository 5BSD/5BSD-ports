--- ocijail/main.cpp.orig
+++ ocijail/main.cpp
@@ -12,6 +12,7 @@
 #include "ocijail/kill.h"
 #include "ocijail/list.h"
 #include "ocijail/main.h"
+#include "ocijail/mount.h"
 #include "ocijail/start.h"
 #include "ocijail/state.h"
 
@@ -77,7 +78,7 @@
 }
 
 runtime_state::locked_state runtime_state::create() {
-    std::filesystem::remove_all(state_dir_);
+    remove_all();
     std::filesystem::create_directories(state_dir_);
     auto fd = ::open(state_lock_.c_str(), O_RDWR | O_CREAT | O_EXLOCK);
     if (fd < 0) {
@@ -88,6 +89,7 @@
 }
 
 void runtime_state::remove_all() {
+    require_unmounted_tree(state_dir_);
     std::filesystem::remove_all(state_dir_);
 }
 
