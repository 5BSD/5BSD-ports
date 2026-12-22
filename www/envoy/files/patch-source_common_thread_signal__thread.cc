--- source/common/thread/signal_thread.cc.orig
+++ source/common/thread/signal_thread.cc
@@ -3,6 +3,11 @@
 #include <sys/types.h>
 
 #include <csignal>
+#if defined(__FreeBSD__)
+#include <cerrno>
+#include <limits>
+#include <sys/thr.h>
+#endif
 #ifdef __linux__
 #include <sys/syscall.h>
 #include <unistd.h>
@@ -22,7 +27,9 @@
 } // namespace
 
 bool terminateThread(const ThreadId& tid) {
-#ifndef WIN32
+#if defined(__FreeBSD__)
+  return signalThread(tid, SIGABRT);
+#elif !defined(WIN32)
   // Assume POSIX-compatible system and signal to the thread.
   return kill(toPlatformTid(tid.getId()), SIGABRT) == 0;
 #else
@@ -35,11 +42,19 @@
 bool signalThread(const ThreadId& tid, int signal) {
 #ifdef __linux__
   return syscall(SYS_tgkill, getpid(), toPlatformTid(tid.getId()), signal) == 0;
+#elif defined(__FreeBSD__)
+  // ThreadId contains pthread_getthreadid_np(), not a pthread_t or process ID.
+  // Reject thr_kill's broadcast sentinel and values outside its native type.
+  if (tid.getId() <= 0 || tid.getId() > std::numeric_limits<long>::max()) {
+    errno = EINVAL;
+    return false;
+  }
+  return thr_kill(static_cast<long>(tid.getId()), signal) == 0;
 #else
-  // Only Linux supports the tgkill system call.
+  // No thread-directed signal implementation for this platform.
   UNREFERENCED_PARAMETER(tid);
   UNREFERENCED_PARAMETER(signal);
-  ENVOY_LOG_MISC(error, "signalThread is only supported on Linux.");
+  ENVOY_LOG_MISC(error, "signalThread is only supported on Linux and FreeBSD.");
   return false;
 #endif
 }
