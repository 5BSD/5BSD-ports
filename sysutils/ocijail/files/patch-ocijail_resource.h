--- /dev/null
+++ ocijail/resource.h
@@ -0,0 +1,35 @@
+#pragma once
+
+#include <sys/types.h>
+#include <sys/rctl.h>
+#include <cerrno>
+#include <stdexcept>
+#include <string>
+#include <system_error>
+#include "nlohmann/json.hpp"
+
+namespace ocijail {
+// The sampled-RSS RCTL limit (annotation io.5bsd.resources.rss.max, an RCTL
+// memory-use sigkill rule per jail) was removed in E5-3 (design
+// kubernetes-e5-runtime-enforcement.md O4): memory limits are
+// linux.resources.memory.limit, enforced by the container's resource domain.
+// A create that still carries the annotation is refused, so a direct OCI
+// client never gets a second, signal-based limit next to the domain's, nor a
+// silent drop of the one it asked for.
+inline constexpr const char* removed_rss_annotation = "io.5bsd.resources.rss.max";
+
+inline void refuse_rss_annotation(const nlohmann::json& config) {
+    if (config.contains("annotations") && config["annotations"].is_object() &&
+        config["annotations"].contains(removed_rss_annotation))
+        throw std::runtime_error(
+            std::string("unsupported annotation ") + removed_rss_annotation +
+            ": the RCTL RSS limit was removed; use linux.resources.memory.limit");
+}
+
+// `ocijail delete` still removes the rule a container created before E5-3
+// recorded in its state (state["rss_rule"]).
+inline void remove_rss_rule(const std::string& rule) {
+    if (!rule.empty() && ::rctl_remove_rule(rule.c_str(), rule.size() + 1, nullptr, 0) < 0 && errno != ESRCH)
+        throw std::system_error(errno, std::system_category(), "removing RSS rule");
+}
+} // namespace ocijail
