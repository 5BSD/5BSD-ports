--- ocijail/features.cpp.orig
+++ ocijail/features.cpp
@@ -71,6 +71,7 @@
         "bind",
     };
 
+    features["annotations"]["io.5bsd.resources.rss.max"] = "1";
     features["ociVersionMin"] = "1.0.0";
     features["ociVersionMax"] = "1.2.0";
     for (auto hook : hooks) {
