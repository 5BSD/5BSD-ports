--- oslo_rootwrap/cmd.py.orig
+++ oslo_rootwrap/cmd.py
@@ -69 +69,16 @@
+def _close_freebsd_fds(lowfd: int) -> None:
+    """Close inherited descriptors from lowfd up, or fail closed."""
+    import ctypes
+
+    if not 3 <= lowfd <= 0xffffffff:
+        raise ValueError('invalid rootwrap descriptor limit')
+    libc = ctypes.CDLL(None, use_errno=True)
+    close_range = libc.close_range
+    close_range.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
+    close_range.restype = ctypes.c_int
+    if close_range(lowfd, 0xffffffff, 0) != 0:
+        error = ctypes.get_errno()
+        raise OSError(error, os.strerror(error))
+
+
 def daemon() -> None:
@@ -113,2 +128,6 @@
         sensible_fd_limit = min(config.rlimit_nofile, fd_limits[0])
+        if sys.platform.startswith('freebsd'):
+            # Inherited descriptors may exceed an already lowered soft limit.
+            # A failed closure must stop rootwrap before it loads or runs rules.
+            _close_freebsd_fds(sensible_fd_limit)
         if fd_limits[0] > sensible_fd_limit:
@@ -116,9 +135,8 @@
             # rlimit to ensure all fds are closed
-            for fd_entry in os.listdir('/proc/self/fd'):
-                # NOTE(dmllr): In a previous patch revision non-numeric
-                # dir entries were silently ignored which reviewers
-                # didn't like. Readd exception handling when it occurs.
-                fd = int(fd_entry)
-                if fd >= sensible_fd_limit:
-                    os.close(fd)
+            if not sys.platform.startswith('freebsd'):
+                for fd_entry in os.listdir('/proc/self/fd'):
+                    # Preserve upstream behavior on other platforms.
+                    fd = int(fd_entry)
+                    if fd >= sensible_fd_limit:
+                        os.close(fd)
             # Unfortunately this inherits to our children, so allow them to
