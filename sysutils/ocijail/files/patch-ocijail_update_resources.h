--- /dev/null
+++ ocijail/update_resources.h
@@ -0,0 +1,94 @@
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
+// Initial placement accepts only jail affinity. Reject resource fields that
+// this runtime cannot enforce instead of starting a container with weaker
+// semantics than the OCI request. CRI-O's private RSS annotation is handled
+// separately and remains explicitly experimental.
+inline std::optional<cpuset_t> create_cpu_mask(const nlohmann::json& config) {
+    if (!config.is_object()) throw std::runtime_error("invalid OCI config object");
+    if (!config.contains("linux") || config["linux"].is_null()) return std::nullopt;
+    const auto& linux = config["linux"];
+    if (!linux.is_object()) throw std::runtime_error("invalid OCI linux object");
+    if (!linux.contains("resources") || linux["resources"].is_null()) return std::nullopt;
+    const auto& resources = linux["resources"];
+    if (!resources.is_object()) throw std::runtime_error("invalid OCI resources object");
+
+    nlohmann::json affinity = nlohmann::json::object();
+    for (const auto& [section, value] : resources.items()) {
+        if (section == "memory" && value.is_object() && value.empty()) continue;
+        if (section != "cpu" || !value.is_object())
+            throw std::runtime_error("unsupported OCI create resource: " + section);
+        nlohmann::json cpu = nlohmann::json::object();
+        for (const auto& [key, field] : value.items()) {
+            if (key == "cpus" || (key == "mems" && field.is_string() && field == "")) {
+                cpu[key] = field;
+            } else if (key == "shares" && field.is_number_integer() && field == 2) {
+                // CRI-O serializes its minimum/default pod weight as 2.
+                // Any non-default weight requires a scheduler controller.
+                continue;
+            } else if (key == "quota" && field.is_number_integer() && field == -1) {
+                // Unlimited quota is a neutral OCI default.
+                continue;
+            } else if (key == "period" && field.is_number_integer() && field == 100000) {
+                // CRI-O's default period has no effect without a finite quota.
+                continue;
+            } else {
+                throw std::runtime_error("unsupported OCI create resource: cpu." + key);
+            }
+        }
+        affinity["cpu"] = std::move(cpu);
+    }
+    return update_cpu_mask(affinity);
+}
+} // namespace ocijail
