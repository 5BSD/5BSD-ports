--- test/with_dummyserver/test_socketlevel.py.orig
+++ test/with_dummyserver/test_socketlevel.py
@@ -32,0 +33 @@
+    SocketServerThread,
@@ -2176 +2177,3 @@
-    def test_request_host_header_ignores_fqdn_dot(self) -> None:
+    def test_request_host_header_ignores_fqdn_dot(self, monkeypatch: pytest.MonkeyPatch) -> None:
+        # localhost. need not resolve to every address family of localhost.
+        monkeypatch.setattr(SocketServerThread, "USE_IPV6", False)
