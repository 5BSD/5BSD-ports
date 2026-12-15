--- test/contrib/test_socks.py.orig
+++ test/contrib/test_socks.py
@@ -792 +792,2 @@
-        proxy_url = f"socks4a://{self.host}:{self.port}"
+        # The test server listens on IPv4; localhost may also resolve to IPv6.
+        proxy_url = f"socks4a://127.0.0.1:{self.port}"
