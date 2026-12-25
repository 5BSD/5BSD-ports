--- tests/test_projectbuilder.py.orig
+++ tests/test_projectbuilder.py
@@ -602 +602,2 @@
+@pytest.mark.filterwarnings('ignore:License classifiers are deprecated:pyproject_hooks.BuildBackendWarning')
 def test_metadata_path_legacy(tmp_dir: str, package_legacy: str) -> None:
