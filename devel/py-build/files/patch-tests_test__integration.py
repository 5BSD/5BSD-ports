--- tests/test_integration.py.orig
+++ tests/test_integration.py
@@ -59,6 +59,10 @@
 
 
 @pytest.mark.network
+@pytest.mark.filterwarnings('ignore:`project.license` as a TOML table is deprecated:pyproject_hooks.BuildBackendWarning')
+@pytest.mark.filterwarnings('ignore:The test command is disabled and references to it are deprecated:pyproject_hooks.BuildBackendWarning')
+@pytest.mark.filterwarnings('ignore:License classifiers are deprecated:pyproject_hooks.BuildBackendWarning')
+@pytest.mark.filterwarnings('ignore:bdist_wheel[.]universal is deprecated:pyproject_hooks.BuildBackendWarning')
 @pytest.mark.parametrize(
     'call',
     [
