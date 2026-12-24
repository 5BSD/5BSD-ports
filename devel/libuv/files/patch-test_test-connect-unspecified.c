--- test/test-connect-unspecified.c.orig
+++ test/test-connect-unspecified.c
@@ -34,23 +34,37 @@
   uv_tcp_t socket6;
   struct sockaddr_in6 addr6;
   uv_connect_t connect6;
+  int r;
 
   loop = uv_default_loop();
 
   ASSERT_OK(uv_tcp_init(loop, &socket4));
   ASSERT_OK(uv_ip4_addr("0.0.0.0", TEST_PORT, &addr4));
-  ASSERT_OK(uv_tcp_connect(&connect4,
-                           &socket4,
-                           (const struct sockaddr*) &addr4,
-                           connect_cb));
+  r = uv_tcp_connect(&connect4,
+                     &socket4,
+                     (const struct sockaddr*) &addr4,
+                     connect_cb);
+#ifdef __FreeBSD__
+  ASSERT(r == 0 || r == UV_ENETUNREACH);
+  if (r != 0)
+    uv_close((uv_handle_t*) &socket4, NULL);
+#else
+  ASSERT_OK(r);
+#endif
 
   if (can_ipv6()) {
     ASSERT_OK(uv_tcp_init(loop, &socket6));
     ASSERT_OK(uv_ip6_addr("::", TEST_PORT, &addr6));
-    ASSERT_OK(uv_tcp_connect(&connect6,
-                             &socket6,
-                             (const struct sockaddr*) &addr6,
-                             connect_cb));
+    r = uv_tcp_connect(&connect6,
+                       &socket6,
+                       (const struct sockaddr*) &addr6,
+                       connect_cb);
+#ifdef __FreeBSD__
+    ASSERT_EQ(r, UV_ENETUNREACH);
+    uv_close((uv_handle_t*) &socket6, NULL);
+#else
+    ASSERT_OK(r);
+#endif
   }
 
   ASSERT_OK(uv_run(loop, UV_RUN_DEFAULT));
