--- os_traits/tests/test_os_traits.py
+++ os_traits/tests/test_os_traits.py
@@ -138,4 +138,4 @@
-def test_owner_trait(self):
-    # Test for owner prefix traits.
-    traits = ot.get_traits('OWNER')
-    self.assertEqual(["OWNER_CYBORG", "OWNER_NOVA"], traits)
+    def test_owner_trait(self):
+        # Test for owner prefix traits.
+        traits = ot.get_traits('OWNER')
+        self.assertEqual(["OWNER_CYBORG", "OWNER_NOVA"], traits)
