--- /dev/null
+++ ocijail/resource.h
@@ -0,0 +1,48 @@
+#pragma once
+
+#include <sys/types.h>
+#include <sys/rctl.h>
+#include <charconv>
+#include <cerrno>
+#include <cstdint>
+#include <limits>
+#include <string>
+#include <system_error>
+#include "nlohmann/json.hpp"
+
+namespace ocijail {
+// Experimental, periodic RSS enforcement. Not a cgroup memory.max equivalent.
+inline std::string rss_limit(const nlohmann::json& config) {
+    constexpr auto key = "io.5bsd.resources.rss.max";
+    if (!config.contains("annotations") || !config["annotations"].contains(key))
+        return {};
+    const auto& value = config["annotations"][key];
+    if (!value.is_string())
+        throw std::runtime_error("RSS limit must be a decimal byte string");
+    auto text = value.get<std::string>();
+    uint64_t amount = 0;
+    auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), amount);
+    if (text.empty() || text.find_first_not_of("0123456789") != std::string::npos ||
+        error != std::errc{} || end != text.data() + text.size() || amount == 0 ||
+        amount > uint64_t(std::numeric_limits<int64_t>::max()))
+        throw std::runtime_error("RSS limit must be positive decimal bytes within int64 range");
+    return std::to_string(amount);
+}
+
+inline std::string rss_rule(const std::string& jail, const std::string& limit) {
+    if (limit.empty()) return {};
+    if (jail.empty() || jail.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.") != std::string::npos)
+        throw std::runtime_error("invalid jail name for RSS rule");
+    return "jail:" + jail + ":memoryuse:sigkill=" + limit + "/jail";
+}
+
+inline void add_rss_rule(const std::string& rule) {
+    if (!rule.empty() && ::rctl_add_rule(rule.c_str(), rule.size() + 1, nullptr, 0) < 0)
+        throw std::system_error(errno, std::system_category(), "installing RSS rule");
+}
+
+inline void remove_rss_rule(const std::string& rule) {
+    if (!rule.empty() && ::rctl_remove_rule(rule.c_str(), rule.size() + 1, nullptr, 0) < 0 && errno != ESRCH)
+        throw std::system_error(errno, std::system_category(), "removing RSS rule");
+}
+} // namespace ocijail
