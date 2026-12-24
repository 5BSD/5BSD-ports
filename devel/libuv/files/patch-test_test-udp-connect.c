--- test/test-udp-connect.c.orig
+++ test/test-udp-connect.c
@@ -128,6 +128,10 @@
   r = uv_udp_connect(&client, (const struct sockaddr*) &tmp_addr);
 #ifdef _WIN32
   ASSERT_EQ(r, UV_EADDRNOTAVAIL);
+#elif defined(__FreeBSD__)
+  ASSERT(r == 0 || r == UV_ENETUNREACH);
+  if (r == 0)
+    ASSERT_OK(uv_udp_connect(&client, NULL));
 #else
   ASSERT_OK(r);
   r = uv_udp_connect(&client, NULL);
