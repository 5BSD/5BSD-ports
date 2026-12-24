--- /dev/null
+++ ocijail/update_resources.h
@@ -0,0 +1,69 @@
+#pragma once
+
+#include <sys/param.h>
+#include <sys/cpuset.h>
+#include <charconv>
+#include <optional>
+#include <stdexcept>
+#include <string_view>
+#include "nlohmann/json.hpp"
+
+namespace ocijail {
+// Validate the entire request before any syscall. Empty CPU/memory objects
+// are emitted by CRI-O even when only CPU affinity was requested.
+inline std::optional<cpuset_t> update_cpu_mask(const nlohmann::json& resources) {
+    if (!resources.is_object())
+        throw std::runtime_error("resources must be an object");
+    std::string cpus;
+    for (const auto& [section, value] : resources.items()) {
+        if (section == "memory" && value.is_object() && value.empty()) continue;
+        if (section != "cpu" || !value.is_object())
+            throw std::runtime_error("unsupported resource update: " + section);
+        for (const auto& [key, field] : value.items()) {
+            if (key == "cpus" && field.is_string()) cpus = field.get<std::string>();
+            else if (key == "mems" && field.is_string() && field == "") continue;
+            else throw std::runtime_error("unsupported resource update: cpu." + key);
+        }
+    }
+    // OCI empty cpus means no change, not expansion to the host CPU set.
+    if (cpus.empty()) return std::nullopt;
+    cpuset_t mask;
+    CPU_ZERO(&mask);
+    auto number = [](std::string_view text) {
+        unsigned value = 0;
+        auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), value);
+        if (text.empty() || error != std::errc{} || end != text.data() + text.size() ||
+            text.find_first_not_of("0123456789") != std::string_view::npos || value >= CPU_SETSIZE)
+            throw std::runtime_error("invalid CPU list");
+        return value;
+    };
+    std::string_view rest(cpus);
+    for (;;) {
+        auto comma = rest.find(',');
+        auto part = rest.substr(0, comma);
+        auto dash = part.find('-');
+        auto first = number(part.substr(0, dash));
+        auto last = dash == part.npos ? first : number(part.substr(dash + 1));
+        if (last < first) throw std::runtime_error("reversed CPU range");
+        for (auto i = first; i <= last; ++i) CPU_SET(i, &mask);
+        if (comma == rest.npos) break;
+        rest.remove_prefix(comma + 1);
+    }
+    return mask;
+}
+// Initial placement uses the same CPU-list validation as an update. Other
+// resource fields retain their existing create-time behavior; this does not
+// claim CPU quota, memory or NUMA enforcement.
+inline std::optional<cpuset_t> create_cpu_mask(const nlohmann::json& config) {
+    const nlohmann::json* value = &config;
+    for (const auto* key : {"linux", "resources", "cpu"}) {
+        if (!value->is_object())
+            throw std::runtime_error("invalid OCI resource object");
+        if (!value->contains(key) || (*value)[key].is_null()) return std::nullopt;
+        value = &(*value)[key];
+    }
+    if (!value->is_object()) throw std::runtime_error("invalid OCI CPU object");
+    if (!value->contains("cpus")) return std::nullopt;
+    return update_cpu_mask(nlohmann::json{{"cpu", {{"cpus", (*value)["cpus"]}}}});
+}
+} // namespace ocijail
