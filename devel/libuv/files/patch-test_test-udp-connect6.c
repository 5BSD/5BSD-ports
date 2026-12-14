--- test/test-udp-connect6.c.orig
+++ test/test-udp-connect6.c
@@ -131,6 +131,8 @@
   r = uv_udp_connect(&client, (const struct sockaddr*) &tmp_addr);
 #ifdef _WIN32
   ASSERT_EQ(r, UV_EADDRNOTAVAIL);
+#elif defined(__FreeBSD__)
+  ASSERT_EQ(r, UV_ENETUNREACH);
 #else
   ASSERT_OK(r);
   r = uv_udp_connect(&client, NULL);
