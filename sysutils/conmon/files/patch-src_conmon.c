--- src/conmon.c.orig
+++ src/conmon.c
@@ -492,6 +492,22 @@
 			kill(-process_group, SIGKILL);
 		else
 			kill(container_pid, SIGKILL);
+#ifdef __FreeBSD__
+		/* The timeout response must not race the exec child's termination.
+		 * reap_children() uses WNOHANG and can miss a child still exiting,
+		 * leaving an orphan zombie visible inside the container jail.
+		 * Signal the exact child as well, in case it changed process group.
+		 * Only wait after a successful signal or an already-exited child.
+		 */
+		if (kill(container_pid, SIGKILL) == 0 || errno == ESRCH) {
+			pid_t reaped;
+			do {
+				reaped = waitpid(container_pid, &container_status, 0);
+			} while (reaped < 0 && errno == EINTR);
+			if (reaped < 0 && errno != ECHILD)
+				nwarn("Failed to reap timed-out container process");
+		}
+#endif
 		exit_message = TIMED_OUT_MESSAGE;
 	} else {
 		exit_status = get_exit_status(container_status);
