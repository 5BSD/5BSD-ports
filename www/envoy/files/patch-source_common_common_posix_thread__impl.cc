--- source/common/common/posix/thread_impl.cc.orig
+++ source/common/common/posix/thread_impl.cc
@@ -14,6 +14,8 @@
 #elif defined(__APPLE__)
 #include <objc/message.h>
 #include <objc/runtime.h>
+#elif defined(__FreeBSD__)
+#include <pthread_np.h>
 #endif
 
 namespace Envoy {
@@ -28,6 +30,8 @@
   uint64_t tid;
   pthread_threadid_np(nullptr, &tid);
   return tid;
+#elif defined(__FreeBSD__)
+  return pthread_getthreadid_np();
 #elif defined(__EMSCRIPTEN__) || defined(__wasm__)
   return static_cast<int64_t>(pthread_self());
 #else
@@ -56,6 +60,11 @@
 #elif defined(__EMSCRIPTEN__) || defined(__wasm__)
   UNREFERENCED_PARAMETER(tid);
   UNREFERENCED_PARAMETER(priority);
+#elif defined(__FreeBSD__)
+  // setpriority() acts on the whole process, and the realtime and idle classes
+  // of rtprio_thread() are not nice values.
+  UNREFERENCED_PARAMETER(tid);
+  ENVOY_LOG_MISC(warn, "thread priority {} is ignored: not supported on FreeBSD", priority);
 #else
 #error "Enable and test pthread id retrieval code for you arch in pthread/thread_impl.cc"
 #endif
@@ -168,6 +177,8 @@
   ASSERT(!joined_);
 #if defined(__linux__) || defined(__EMSCRIPTEN__) || defined(__wasm__)
   return ThreadId(static_cast<int64_t>(thread_handle_->handle()));
+#elif defined(__FreeBSD__)
+  return ThreadId(static_cast<int64_t>(reinterpret_cast<intptr_t>(thread_handle_->handle())));
 #elif defined(__APPLE__)
   uint64_t tid;
   pthread_threadid_np(thread_handle_->handle(), &tid);
@@ -243,6 +254,8 @@
   return static_cast<int>(std::round(thread_priority * 100.0));
 #elif defined(__EMSCRIPTEN__) || defined(__wasm__)
   return 0;
+#elif defined(__FreeBSD__)
+  return 0;
 #else
 #error "Enable and test pthread id retrieval code for you arch in pthread/thread_impl.cc"
 #endif
@@ -255,6 +268,8 @@
   uint64_t tid;
   pthread_threadid_np(pthread_self(), &tid);
   return ThreadId(tid);
+#elif defined(__FreeBSD__)
+  return ThreadId(static_cast<int64_t>(reinterpret_cast<intptr_t>(pthread_self())));
 #else
 #error "Enable and test pthread id retrieval code for you arch in pthread/thread_impl.cc"
 #endif
