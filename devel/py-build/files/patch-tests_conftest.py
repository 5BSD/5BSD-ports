--- tests/conftest.py.orig
+++ tests/conftest.py
@@ -160 +160 @@
-    os.chmod(file, ~stat.S_IRWXU)
+    os.chmod(file, stat.S_IMODE(orig_stat) & ~stat.S_IRWXU)
