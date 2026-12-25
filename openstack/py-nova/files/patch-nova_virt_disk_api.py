--- nova/virt/disk/api.py.orig
+++ nova/virt/disk/api.py
@@ -220,7 +220,7 @@
         # For raw, we can directly inspect the file system
         try:
             processutils.execute('e2label', image.path)
-        except processutils.ProcessExecutionError as e:
+        except (processutils.ProcessExecutionError, FileNotFoundError) as e:
             LOG.debug('Unable to determine label for image %(image)s with '
                       'error %(error)s. Cannot resize.',
                       {'image': image,
--- nova/tests/unit/virt/disk/test_api.py.orig
+++ nova/tests/unit/virt/disk/test_api.py
@@ -56,6 +56,12 @@
         self.assertTrue(api.is_image_extendable(image))
         mock_exec.assert_called_once_with('e2label', imgfile)
 
+    @mock.patch('oslo_concurrency.processutils.execute', autospec=True,
+                side_effect=FileNotFoundError)
+    def test_is_image_extendable_raw_without_e2fsprogs(self, mock_exec):
+        image = imgmodel.LocalFileImage('/fake/disk', imgmodel.FORMAT_RAW)
+        self.assertFalse(api.is_image_extendable(image))
+
     @mock.patch('oslo_concurrency.processutils.execute', autospec=True)
     def test_resize2fs_success(self, mock_exec):
         imgfile = tempfile.NamedTemporaryFile()
