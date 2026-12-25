--- source/common/thread/signal_thread.cc.orig
+++ source/common/thread/signal_thread.cc
@@ -6,6 +6,8 @@
 #ifdef __linux__
 #include <sys/syscall.h>
 #include <unistd.h>
+#elif defined(__FreeBSD__)
+#include <sys/thr.h>
 #endif
 
 #include "source/common/common/logger.h"
@@ -22,7 +24,10 @@
 } // namespace
 
 bool terminateThread(const ThreadId& tid) {
-#ifndef WIN32
+#ifdef __FreeBSD__
+  // A ThreadId is a thread ID here, which kill() does not accept.
+  return signalThread(tid, SIGABRT);
+#elif !defined(WIN32)
   // Assume POSIX-compatible system and signal to the thread.
   return kill(toPlatformTid(tid.getId()), SIGABRT) == 0;
 #else
@@ -35,11 +40,14 @@
 bool signalThread(const ThreadId& tid, int signal) {
 #ifdef __linux__
   return syscall(SYS_tgkill, getpid(), toPlatformTid(tid.getId()), signal) == 0;
+#elif defined(__FreeBSD__)
+  // thr_kill() takes -1 as every other thread of the process.
+  return tid.getId() > 0 && thr_kill(static_cast<long>(tid.getId()), signal) == 0;
 #else
-  // Only Linux supports the tgkill system call.
+  // Only Linux and FreeBSD have a call that signals a thread by its ID.
   UNREFERENCED_PARAMETER(tid);
   UNREFERENCED_PARAMETER(signal);
-  ENVOY_LOG_MISC(error, "signalThread is only supported on Linux.");
+  ENVOY_LOG_MISC(error, "signalThread is only supported on Linux and FreeBSD.");
   return false;
 #endif
 }
