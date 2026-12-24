--- tests_core/test_build_thyself.py.orig
+++ tests_core/test_build_thyself.py
@@ -13 +13 @@
-    proj_dir = osp.dirname(osp.dirname(osp.abspath(buildapi.__file__)))
+    proj_dir = osp.dirname(osp.dirname(osp.abspath(__file__)))
