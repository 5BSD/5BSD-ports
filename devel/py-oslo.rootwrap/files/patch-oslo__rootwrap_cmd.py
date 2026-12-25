--- oslo_rootwrap/cmd.py.orig
+++ oslo_rootwrap/cmd.py
@@ -111,16 +111,21 @@
         # Lower our ulimit to a reasonable value to regain performance.
         fd_limits = resource.getrlimit(resource.RLIMIT_NOFILE)
         sensible_fd_limit = min(config.rlimit_nofile, fd_limits[0])
+        if sys.platform.startswith('freebsd'):
+            # There is no /proc/self/fd, and close_range(2) needs no list. It
+            # also reaches descriptors above a limit that was lowered before.
+            os.closerange(sensible_fd_limit, 2**31 - 1)
         if fd_limits[0] > sensible_fd_limit:
             # Close any fd beyond sensible_fd_limit prior adjusting our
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
+                    # NOTE(dmllr): In a previous patch revision non-numeric
+                    # dir entries were silently ignored which reviewers
+                    # didn't like. Readd exception handling when it occurs.
+                    fd = int(fd_entry)
+                    if fd >= sensible_fd_limit:
+                        os.close(fd)
             # Unfortunately this inherits to our children, so allow them to
             # re-raise by passing through the hard limit unmodified
             resource.setrlimit(
