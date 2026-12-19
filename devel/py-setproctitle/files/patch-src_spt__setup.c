--- src/spt_setup.c.orig
+++ src/spt_setup.c
@@ -15,6 +15,12 @@
 
 #include <string.h>
 
+#if defined(__FreeBSD__)
+#include <sys/types.h>
+#include <sys/sysctl.h>
+#include <unistd.h>
+#endif
+
 /* Darwin doesn't export environ */
 #if defined(__darwin__)
 #include <crt_externs.h>
@@ -216,6 +222,50 @@
     return rv;
 }
 
+#if defined(__FreeBSD__)
+/* FreeBSD: copy the process arguments from kern.proc.args.  The argv area
+ * does not sit just below environ there, so find_argv_from_env() cannot
+ * locate it, and on this platform the title is set with setproctitle(3),
+ * which never writes the argv area: a copy of the strings is all that
+ * save_ps_display_args() and the initial title need. */
+static int
+get_args_from_sysctl(int *argc_o, char ***argv_o)
+{
+    int mib[4] = { CTL_KERN, KERN_PROC, KERN_PROC_ARGS, (int)getpid() };
+    size_t len = 0, i;
+    char *buf = NULL, **argv = NULL;
+    int argc = 0, n;
+
+    if (sysctl(mib, 4, NULL, &len, NULL, 0) == -1 || len == 0) {
+        spt_debug("kern.proc.args size failed");
+        return -1;
+    }
+    if (!(buf = (char *)malloc(len + 1))) { return -1; }
+    if (sysctl(mib, 4, buf, &len, NULL, 0) == -1 || len == 0) {
+        spt_debug("kern.proc.args failed");
+        free(buf);
+        return -1;
+    }
+    buf[len] = '\0';
+    for (i = 0; i < len; i++) {
+        if (buf[i] == '\0') { argc++; }
+    }
+    if (!(argv = (char **)calloc(argc + 1, sizeof(char *)))) {
+        free(buf);
+        return -1;
+    }
+    for (i = 0, n = 0; n < argc; n++) {
+        argv[n] = buf + i;
+        i += strlen(buf + i) + 1;
+    }
+    /* buf and argv live for the life of the process, like the real argv. */
+    *argc_o = argc;
+    *argv_o = argv;
+    spt_debug("got %d arguments from kern.proc.args", argc);
+    return 0;
+}
+#endif
+
 /* Read the number of arguments and the first argument from /proc/pid/cmdline
  *
  * Return 0 if found, else -1. Return arg0 in a malloc'd array.
@@ -375,6 +425,11 @@
     if (arg0 && !argv) {
         if (!(argv = find_argv_from_env(argc, arg0))) {
             spt_debug("couldn't find argv from environ");
+#if defined(__FreeBSD__)
+            if (0 == get_args_from_sysctl(argc_o, argv_o)) {
+                rv = 0;
+            }
+#endif
             goto exit;
         }
     }
