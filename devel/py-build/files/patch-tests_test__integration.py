--- tests/test_integration.py.orig
+++ tests/test_integration.py
@@ -61,0 +62,4 @@
+@pytest.mark.filterwarnings('ignore:`project.license` as a TOML table is deprecated:pyproject_hooks.BuildBackendWarning')
+@pytest.mark.filterwarnings('ignore:The test command is disabled and references to it are deprecated:pyproject_hooks.BuildBackendWarning')
+@pytest.mark.filterwarnings('ignore:License classifiers are deprecated:pyproject_hooks.BuildBackendWarning')
+@pytest.mark.filterwarnings('ignore:bdist_wheel[.]universal is deprecated:pyproject_hooks.BuildBackendWarning')
@@ -114,2 +118,2 @@
-        exe = os.path.join(os.path.dirname(sys.executable), exe_name)
-        if os.path.exists(exe):
+        exe = os.environ.get('PY_BUILD_TEST_ENTRYPOINT') or os.path.join(os.path.dirname(sys.executable), exe_name)
+        if os.path.isfile(exe) and os.access(exe, os.X_OK):
@@ -116,0 +121,2 @@
+        elif os.environ.get('PY_BUILD_TEST_ENTRYPOINT'):
+            pytest.fail(f'staged pyproject-build entrypoint is not executable: {exe}')
