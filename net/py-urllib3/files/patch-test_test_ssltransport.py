--- test/test_ssltransport.py.orig
+++ test/test_ssltransport.py
@@ -138 +138 @@
-            SSLTransport(sock, context)
+            SSLTransport(sock, context, server_hostname="localhost")
