--- pyclang/runner.py.orig
+++ pyclang/runner.py
@@ -194,7 +194,13 @@
             try:
                 return _get_call_cmd('run-clang-tidy')
             except FileNotFoundSystemExit:
-                return _get_call_cmd('run-clang-tidy.py')
+                try:
+                    return _get_call_cmd('run-clang-tidy.py')
+                except FileNotFoundSystemExit:
+                    return _get_call_cmd('%%LLVM_PREFIX%%/bin/run-clang-tidy') + [
+                        '-clang-tidy-binary=%%LLVM_PREFIX%%/bin/clang-tidy',
+                        '-clang-apply-replacements-binary=%%LLVM_PREFIX%%/bin/clang-apply-replacements',
+                    ]
 
     def _run(self, folder, output_dir):
         for func in self._call_chain:
