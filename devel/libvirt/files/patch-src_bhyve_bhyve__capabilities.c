--- src/bhyve/bhyve_capabilities.c	2026-12-19 04:30:27.857305000 +0000
+++ src/bhyve/bhyve_capabilities.c	2026-12-19 04:32:29.970018000 +0000
@@ -39,6 +39,9 @@

 #define VIR_FROM_THIS   VIR_FROM_BHYVE

+/* This is an NVRAM template, not a loader (see bhyve_firmware.c). */
+#define BHYVE_NVRAM_TEMPLATE "BHYVE_UEFI_VARS.fd"
+
 VIR_LOG_INIT("bhyve.bhyve_capabilities");


@@ -120,8 +123,9 @@
         VIR_DOMAIN_CAPS_ENUM_SET(caps->os.loader.readonly,
                                  VIR_TRISTATE_BOOL_YES);

-        caps->os.loader.values.values = firmwares->values;
+        caps->os.loader.values.values = g_steal_pointer(&firmwares->values);
         caps->os.loader.values.nvalues = firmwares->nvalues;
+        firmwares->nvalues = 0;
     }


@@ -184,6 +188,9 @@
     g_autoptr(DIR) dir = NULL;
     struct dirent *entry;
     size_t firmwares_alloc = 0;
+    size_t i;
+    int rc;
+    bool success = false;
     struct _virBhyveDriverConfig *cfg = virBhyveDriverGetConfig(conn);
     const char *firmware_dir = cfg->firmwareDir;
     virDomainCapsStringValues *firmwares = NULL;
@@ -199,22 +206,40 @@

     firmwares = g_new0(virDomainCapsStringValues, 1);

-    if (virDirOpenIfExists(&dir, firmware_dir) > 0) {
-        while ((virDirRead(dir, &entry, firmware_dir)) > 0) {
+    rc = virDirOpenIfExists(&dir, firmware_dir);
+    if (rc < 0)
+        goto cleanup;
+    if (rc > 0) {
+        while ((rc = virDirRead(dir, &entry, firmware_dir)) > 0) {
+            if (entry->d_name[0] == '.' ||
+                STREQ(entry->d_name, BHYVE_NVRAM_TEMPLATE))
+                continue;
+
             VIR_RESIZE_N(firmwares->values, firmwares_alloc, firmwares->nvalues, 1);
             firmwares->values[firmwares->nvalues] = g_strdup_printf("%s/%s",
                                                     firmware_dir, entry->d_name);
             firmwares->nvalues++;
         }
-    } else {
-        VIR_WARN("Cannot open firmware directory %s", firmware_dir);
+        if (rc < 0)
+            goto cleanup;
     }

     if (virBhyveDomainCapsFill(caps, bhyve_caps, firmwares) < 0)
         goto cleanup;

+    success = true;
+
  cleanup:
+    if (firmwares) {
+        for (i = 0; i < firmwares->nvalues; i++)
+            g_free(firmwares->values[i]);
+        VIR_FREE(firmwares->values);
+    }
     VIR_FREE(firmwares);
+    if (!success) {
+        virObjectUnref(caps);
+        caps = NULL;
+    }
     virObjectUnref(cfg);
     return caps;
 }
