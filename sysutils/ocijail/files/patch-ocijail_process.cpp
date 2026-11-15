--- ocijail/process.cpp.orig
+++ ocijail/process.cpp
@@ -1,6 +1,7 @@
 #include <err.h>
 #include <signal.h>
 #include <sys/stat.h>
+#include <sys/procctl.h>
 #include <unistd.h>
 #include <filesystem>
 #include <sstream>
@@ -107,6 +108,13 @@
             }
             env_.push_back(arg.get<std::string>());
         }
+    }
+
+    if (process_json.contains("noNewPrivileges")) {
+        if (!process_json["noNewPrivileges"].is_boolean()) {
+            malformed_config("process.noNewPrivileges must be a boolean");
+        }
+        no_new_privileges_ = process_json["noNewPrivileges"];
     }
 
     if (process_json.contains("terminal")) {
@@ -298,6 +306,16 @@
     // Unblock signals
     reset_signals();
 
+    // Apply to this child before exec; never silently ignore a requested
+    // restriction if the running kernel cannot enforce it.
+    if (no_new_privileges_) {
+        int state = PROC_NO_NEW_PRIVS_ENABLE;
+        if (::procctl(P_PID, 0, PROC_NO_NEW_PRIVS_CTL, &state) < 0) {
+            throw std::system_error{errno, std::system_category(),
+                                    "enabling process.noNewPrivileges"};
+        }
+    }
+
     // Set the uid, gid etc.
     set_uid_gid();
 
