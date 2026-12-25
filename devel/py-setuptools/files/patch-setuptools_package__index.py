--- setuptools/package_index.py
+++ setuptools/package_index.py
@@ -797,6 +797,10 @@
         if name.endswith('.egg.zip'):
             name = name[:-4]  # strip the extra .zip before download
 
+        # A URL path component may decode to an absolute or nested path.
+        # Downloads must use a single filename inside tmpdir.
+        if '/' in name or '\\' in name or name in ('.', '..'):
+            raise ValueError(f"Invalid download filename {name!r}")
         filename = os.path.join(tmpdir, name)
 
         # Download the file
