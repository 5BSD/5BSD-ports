--- fdbmonitor/fdbmonitor.cpp.orig	2026-04-16 19:21:39 UTC
+++ fdbmonitor/fdbmonitor.cpp
@@ -27,6 +27,8 @@
 
 #ifdef __linux__
 #include <sys/prctl.h>
+#elif defined(__FreeBSD__)
+#include<sys/procctl.h>
 #endif
 
 #include <sys/wait.h>
@@ -758,7 +760,10 @@ void start_process(Command* cmd, ProcessID id, uid_t u
 		signal(SIGHUP, SIG_DFL);
 		signal(SIGINT, SIG_DFL);
 		signal(SIGTERM, SIG_DFL);
-
+#ifdef __linux__
+		signal(SIGCHLD, SIG_DFL);
+#endif
+		sigprocmask(SIG_SETMASK, mask, nullptr);
 		/* All output in this block should be to stdout (for SevInfo messages) or stderr (for SevError messages) */
 		/* Using log_msg() or log_err() from the child will cause the logs to be written incorrectly */
 		dup2(cmd->pipes[0][1], fileno(stdout));
@@ -787,13 +792,15 @@ void start_process(Command* cmd, ProcessID id, uid_t u
 		}
 
 #ifdef __linux__
-		signal(SIGCHLD, SIG_DFL);
-
-		sigprocmask(SIG_SETMASK, mask, nullptr);
-
 		/* death of our parent raises SIGHUP */
 		prctl(PR_SET_PDEATHSIG, SIGHUP);
 		if (getppid() == 1) /* parent already died before prctl */
+			exit(0);
+#elif defined(__FreeBSD__)
+		/* death of our parent raises SIGHUP */
+		const int sig = SIGHUP;
+		procctl(P_PID, 0, PROC_PDEATHSIG_CTL, (void*)&sig);
+		if (getppid() == 1) /* parent already died before procctl */
 			exit(0);
 #endif
 
@@ -1624,9 +1631,11 @@ int main(int argc, char** argv) {
 			load_conf(confpath.c_str(), uid, gid, &normal_mask, &rfds, &maxfd);
 			reload_additional_watches = false;
 #elif defined(__APPLE__) || defined(__FreeBSD__)
-			load_conf(confpath.c_str(), uid, gid, &normal_mask, watched_fds, &maxfd);
+			/* Watch before reading: a change made while the file is read raises a new event.  Watching
+			 * afterwards loses a write made in between, and the old configuration stays in force. */
 			watch_conf_file(kq, &conff_fd, confpath.c_str());
 			watch_conf_dir(kq, &confd_fd, confdir);
+			load_conf(confpath.c_str(), uid, gid, &normal_mask, watched_fds, &maxfd);
 #endif
 		}
 
@@ -1698,16 +1707,11 @@ int main(int argc, char** argv) {
 			switch (ev.filter) {
 			case EVFILT_VNODE:
 				struct kevent timeout;
-				// This could be the conf dir or conf file
-				if (ev.ident == confd_fd) {
-					/* Changes in the directory holding the conf file; schedule a future timeout to reset watches and
-					 * reload the conf */
-					EV_SET(&timeout, 1, EVFILT_TIMER, EV_ADD | EV_ONESHOT, 0, 200, nullptr);
-					kevent(kq, &timeout, 1, nullptr, 0, nullptr);
-				} else {
-					/* Direct writes to the conf file; reload! */
-					reload = true;
-				}
+				/* Changes in the conf file or the directory holding it; schedule a future timeout to reset watches
+				 * and reload the conf.  A writer that truncates the file (NOTE_ATTRIB) gets time to write the rest,
+				 * as IN_CLOSE_WRITE gives on Linux; each further event restarts the timer. */
+				EV_SET(&timeout, 1, EVFILT_TIMER, EV_ADD | EV_ONESHOT, 0, 200, nullptr);
+				kevent(kq, &timeout, 1, nullptr, 0, nullptr);
 				break;
 			case EVFILT_TIMER:
 				reload = true;
