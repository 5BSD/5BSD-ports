--- tests/test_unit.py.orig
+++ tests/test_unit.py
@@ -563,11 +563,15 @@
             except Exception:
                 self.assertIsNone(ans, f"exception raised for expression {s!r}")
             else:
-                self.assertEqual(
-                    ans,
-                    resultValue,
-                    f"failed to evaluate {s}, got {resultValue:f}",
-                )
+                if s == "exp(1)":
+                    # libm exp(1) may differ from the constant e by one ULP.
+                    self.assertAlmostEqual(ans, resultValue, places=14)
+                else:
+                    self.assertEqual(
+                        ans,
+                        resultValue,
+                        f"failed to evaluate {s}, got {resultValue:f}",
+                    )
                 print(s, "->", resultValue)
 
         test("9", 9)
