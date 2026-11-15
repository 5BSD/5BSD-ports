--- ocijail/jail.cpp.orig
+++ ocijail/jail.cpp
@@ -14,7 +14,11 @@
 
 void jail::config::set(const std::string& key, const value& val) {
     // Validate parameter types
-    if (key == "jid" || key == "devfs_ruleset" || key == "enforce_statfs") {
+    if (key == "jid") {
+        assert(std::holds_alternative<int32_t>(val) ||
+               std::holds_alternative<uint32_t>(val));
+    } else if (key == "devfs_ruleset" || key == "enforce_statfs" ||
+               key == "children.cur" || key == "children.max") {
         assert(std::holds_alternative<uint32_t>(val));
     } else if (key == "ip4" || key == "ip6" || key == "sysvmsg" ||
                key == "sysvsem" || key == "sysvshm") {
@@ -25,7 +29,9 @@
         assert(std::holds_alternative<ns>(val) &&
                std::get<ns>(val) != DISABLED);
     } else if (key == "persist" || key.starts_with("allow.")) {
-        assert(std::holds_alternative<std::monostate>(val));
+        // Setters use an empty iovec; getters supply a numeric result buffer.
+        assert(std::holds_alternative<std::monostate>(val) ||
+               std::holds_alternative<uint32_t>(val));
     } else {
         assert(std::holds_alternative<std::string>(val));
     }
