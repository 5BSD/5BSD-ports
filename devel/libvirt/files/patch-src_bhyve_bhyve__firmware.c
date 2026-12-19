--- src/bhyve/bhyve_firmware.c	2026-12-19 04:22:01.408692000 +0000
+++ src/bhyve/bhyve_firmware.c	2026-12-19 04:22:01.508277000 +0000
@@ -121,6 +121,7 @@
     virDomainLoaderDef *loader = def->os.loader;
     const char *firmware_dir = cfg->firmwareDir;
     struct dirent *entry;
+    int rc;
     g_autofree char *matching_firmware = NULL;
     g_autofree char *matching_nvram_template = NULL;
     g_autofree char *first_found = NULL;
@@ -131,8 +132,10 @@
     if (def->os.firmware == VIR_DOMAIN_OS_DEF_FIRMWARE_NONE)
         goto out;

-    if (virDirOpenIfExists(&dir, firmware_dir) > 0) {
-        while ((virDirRead(dir, &entry, firmware_dir)) > 0) {
+    if ((rc = virDirOpenIfExists(&dir, firmware_dir)) < 0)
+        return -1;
+    if (rc > 0) {
+        while ((rc = virDirRead(dir, &entry, firmware_dir)) > 0) {
             if (g_str_has_prefix(entry->d_name, "."))
                 continue;

@@ -144,9 +147,13 @@
                 STREQ(entry->d_name, BHYVE_DEFAULT_NVRAM_TEMPLATE))
                 matching_nvram_template = g_strdup(entry->d_name);

-            if (!first_found)
+            /* The NVRAM template is not executable firmware. */
+            if (!first_found &&
+                STRNEQ(entry->d_name, BHYVE_DEFAULT_NVRAM_TEMPLATE))
                 first_found = g_strdup(entry->d_name);
         }
+        if (rc < 0)
+            return -1;
     }

     if (!matching_firmware) {
