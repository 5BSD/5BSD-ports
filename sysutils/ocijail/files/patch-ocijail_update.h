--- /dev/null
+++ ocijail/update.h
@@ -0,0 +1,14 @@
+#pragma once
+#include "ocijail/main.h"
+
+namespace ocijail {
+struct update {
+    static void init(main_app& app);
+private:
+    explicit update(main_app& app);
+    void run();
+    main_app& app_;
+    std::string id_;
+    std::string resources_;
+};
+}
