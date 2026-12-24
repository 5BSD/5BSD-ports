--- pathspec/_backends/re2/_base.py.orig	2026-12-21 00:00:00 UTC
+++ pathspec/_backends/re2/_base.py
@@ -16,6 +16,6 @@
 try:
 	import re2
 	re2_error = None
-except ModuleNotFoundError as e:
+except ImportError as e:
 	re2 = None  # type: ignore[assignment]
 	re2_error = e.with_traceback(None)
 	RE2_OPTIONS = None
--- pathspec/_backends/re2/pathspec.py.orig	2026-12-21 00:00:00 UTC
+++ pathspec/_backends/re2/pathspec.py
@@ -14,5 +14,5 @@
 try:
 	import re2
-except ModuleNotFoundError:
+except ImportError:
 	re2 = None  # type: ignore[assignment]
 
--- pathspec/_backends/re2/gitignore.py.orig	2026-12-21 00:00:00 UTC
+++ pathspec/_backends/re2/gitignore.py
@@ -12,5 +12,5 @@
 try:
 	import re2
-except ModuleNotFoundError:
+except ImportError:
 	re2 = None  # type: ignore[assignment]
 
