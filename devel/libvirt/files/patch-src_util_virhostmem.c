--- src/util/virhostmem.c
+++ src/util/virhostmem.c
@@ -68,7 +68,8 @@
         const char *sysctl_name;
+        bool optional;
     } sysctl_map[] = {
-        {VIR_NODE_MEMORY_STATS_TOTAL, "vm.stats.vm.v_page_count"},
-        {VIR_NODE_MEMORY_STATS_FREE, "vm.stats.vm.v_free_count"},
-        {VIR_NODE_MEMORY_STATS_CACHED, "vm.stats.vm.v_cache_count"},
-        {NULL, NULL}
+        {VIR_NODE_MEMORY_STATS_TOTAL, "vm.stats.vm.v_page_count", false},
+        {VIR_NODE_MEMORY_STATS_FREE, "vm.stats.vm.v_free_count", false},
+        {VIR_NODE_MEMORY_STATS_CACHED, "vm.stats.vm.v_cache_count", true},
+        {NULL, NULL, false}
     };
@@ -94,6 +95,9 @@
                          &value_size, NULL, 0) < 0) {
-            virReportSystemError(errno,
-                                 _("sysctl failed for '%1$s'"),
-                                 sysctl_map[i].sysctl_name);
-            return -1;
+            if (!sysctl_map[i].optional || errno != ENOENT) {
+                virReportSystemError(errno,
+                                     _("sysctl failed for '%1$s'"),
+                                     sysctl_map[i].sysctl_name);
+                return -1;
+            }
+            value = 0;
         }
