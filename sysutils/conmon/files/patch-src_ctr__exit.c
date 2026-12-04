--- src/ctr_exit.c.orig
+++ src/ctr_exit.c
@@ -13,6 +13,7 @@
 #include <glib.h>
 #include <glib-unix.h>
 #include <signal.h>
+#include <stdint.h>
 #include <stdlib.h>
 #include <unistd.h>
 
@@ -54,11 +55,11 @@
 				if (kill(container_pid, 0) == 0) {
 					/* Container process is still alive but not our child.
 					 * Don't quit the main loop yet. */
-					ninfof("Container process %d is still alive but not a direct child", container_pid);
+					ninfof("Container process %jd is still alive but not a direct child", (intmax_t)container_pid);
 					return;
 				} else if (errno == ESRCH) {
 					/* Container process has exited */
-					ninfof("Container process %d has exited (detected via kill probe)", container_pid);
+					ninfof("Container process %jd has exited (detected via kill probe)", (intmax_t)container_pid);
 					/* Simulate container exit callback */
 					container_status = 0; /* We can't get the real exit status */
 					container_pid = -1;
