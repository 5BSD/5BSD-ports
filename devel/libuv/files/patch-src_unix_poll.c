--- src/unix/poll.c.orig
+++ src/unix/poll.c
@@ -83,6 +83,16 @@
     err = uv__nonblock_fcntl(fd, 1);
 #endif
 
+#if defined(__FreeBSD__)
+  /* kqueue descriptors reject both FIONBIO and F_SETFL.  A no-change,
+   * zero-event kevent identifies them without consuming pending events. */
+  if (err == UV_ENOTTY) {
+    struct timespec timeout = {0, 0};
+    if (kevent(fd, NULL, 0, NULL, 0, &timeout) == 0)
+      err = 0;
+  }
+#endif
+
   if (err)
     return err;
 
