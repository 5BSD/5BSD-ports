--- nova/privsep/path.py.orig
+++ nova/privsep/path.py
@@ -68,8 +68,20 @@
     shutil.move(source_path, dest_path)
 
 
-@nova.privsep.sys_admin_pctxt.entrypoint
 def utime(path):
+    try:
+        # Files that belong to nova need no privileges.
+        _utime(path)
+    except PermissionError:
+        _privileged_utime(path)
+
+
+@nova.privsep.sys_admin_pctxt.entrypoint
+def _privileged_utime(path):
+    _utime(path)
+
+
+def _utime(path):
     if not os.path.exists(path):
         raise exception.FileNotFound(file_path=path)
 
--- nova/tests/unit/privsep/test_path.py.orig
+++ nova/tests/unit/privsep/test_path.py
@@ -118,6 +118,18 @@
         mock_exists.assert_called_with('/fake/path')
         mock_utime.assert_called_with('/fake/path', None)
 
+    @mock.patch.object(nova.privsep.path, '_privileged_utime')
+    @mock.patch('os.path.exists', return_value=True)
+    @mock.patch('os.utime')
+    def test_utime_uses_privileges_only_when_needed(
+            self, mock_utime, mock_exists, mock_privileged):
+        nova.privsep.path.utime('/fake/path')
+        mock_privileged.assert_not_called()
+
+        mock_utime.side_effect = PermissionError
+        nova.privsep.path.utime('/fake/path')
+        mock_privileged.assert_called_once_with('/fake/path')
+
     @mock.patch('os.path.exists', return_value=False)
     def test_utime_file_not_found(self, mock_exists):
         self.assertRaises(exception.FileNotFound,
