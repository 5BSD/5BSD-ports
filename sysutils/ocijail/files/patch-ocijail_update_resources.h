--- /dev/null
+++ ocijail/update_resources.h
@@ -0,0 +1,206 @@
+#pragma once
+
+#include <sys/param.h>
+#include <sys/cpuset.h>
+#include <charconv>
+#include <limits>
+#include <optional>
+#include <stdexcept>
+#include <string>
+#include <string_view>
+#include "nlohmann/json.hpp"
+#include "ocijail/rdom_cpu.h"
+
+namespace ocijail {
+// A parsed resources section: the CPU affinity (applied with cpuset) and the
+// CPU bandwidth request (applied through the resource domain, E5-1).
+struct parsed_resources {
+    std::optional<cpuset_t> mask;
+    cpu_request cpu;
+};
+
+namespace detail {
+inline cpuset_t parse_cpu_list(const std::string& cpus) {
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
+
+// OCI integers arrive as signed or unsigned JSON numbers; a value above
+// int64_t is saturated (a quota that large is clamped by the domain layer, a
+// period that large is out of range either way).
+inline bool json_integer(const nlohmann::json& field, int64_t* out, bool* above = nullptr) {
+    if (above != nullptr) *above = false;
+    if (field.is_number_unsigned()) {
+        auto v = field.get<uint64_t>();
+        if (v > uint64_t(std::numeric_limits<int64_t>::max())) {
+            if (above != nullptr) *above = true;
+            *out = std::numeric_limits<int64_t>::max();
+        } else {
+            *out = int64_t(v);
+        }
+        return true;
+    }
+    if (field.is_number_integer()) {
+        *out = field.get<int64_t>();
+        return true;
+    }
+    return false;
+}
+
+// cpu.quota and cpu.period under a kernel that can enforce them (E5-1).  The
+// units are microseconds.  `creating` selects the create rules: quota 0 and
+// period 0 are not "no change" there.  Returns true if the key was consumed.
+inline bool parse_cpu_bandwidth_key(const std::string& key, const nlohmann::json& field,
+                                    bool creating, cpu_request& req) {
+    const std::string where = creating ? "OCI create resource" : "resource update";
+    if (key == "quota") {
+        int64_t quota = 0;
+        bool above = false;
+        if (!json_integer(field, &quota, &above))
+            throw std::runtime_error("invalid " + where + ": cpu.quota must be an integer");
+        if (quota == 0) {
+            if (creating)
+                throw std::runtime_error("invalid " + where +
+                                         ": cpu.quota 0 is not valid (use -1 for unlimited)");
+            return true;  // update: no change
+        }
+        if (quota != -1 && quota < cpu_quota_min_us)
+            throw std::runtime_error("invalid " + where + ": cpu.quota " + std::to_string(quota) +
+                                     " must be -1 or at least " + std::to_string(cpu_quota_min_us) +
+                                     " microseconds");
+        req.quota_us = quota;
+        return true;
+    }
+    if (key == "period") {
+        int64_t period = 0;
+        if (!json_integer(field, &period) || period < 0)
+            throw std::runtime_error("invalid " + where + ": cpu.period must be a non-negative integer");
+        if (period == 0) return true;  // not given / no change
+        if (uint64_t(period) < cpu_period_min_us || uint64_t(period) > cpu_period_max_us)
+            throw std::runtime_error("invalid " + where + ": cpu.period " + std::to_string(period) +
+                                     " must be between " + std::to_string(cpu_period_min_us) +
+                                     " and " + std::to_string(cpu_period_max_us) + " microseconds");
+        req.period_us = uint64_t(period);
+        return true;
+    }
+    return false;
+}
+
+// cpu.shares: the neutral weights (0 and 2).  Any other value is a request for
+// CPU weight, which this runtime does not implement, and stays rejected.
+inline bool neutral_shares(const nlohmann::json& field) {
+    int64_t shares = 0;
+    return json_integer(field, &shares) && (shares == 0 || shares == 2);
+}
+}  // namespace detail
+
+// Validate the entire request before any syscall. Empty CPU/memory objects
+// are emitted by CRI-O even when only CPU affinity was requested.  With
+// caps.cpu_quota, cpu.quota and cpu.period are accepted and returned in
+// `cpu`; without it they are rejected as before, so a kernel that cannot
+// enforce them never accepts and drops them.
+inline parsed_resources parse_update_resources(const nlohmann::json& resources,
+                                               const resource_caps& caps = {}) {
+    if (!resources.is_object())
+        throw std::runtime_error("resources must be an object");
+    parsed_resources out;
+    std::string cpus;
+    for (const auto& [section, value] : resources.items()) {
+        if (section == "memory" && value.is_object() && value.empty()) continue;
+        if (section != "cpu" || !value.is_object())
+            throw std::runtime_error("unsupported resource update: " + section);
+        for (const auto& [key, field] : value.items()) {
+            if (key == "cpus" && field.is_string()) cpus = field.get<std::string>();
+            else if (key == "mems" && field.is_string() && field == "") continue;
+            else if (caps.cpu_quota && detail::parse_cpu_bandwidth_key(key, field, false, out.cpu)) continue;
+            else if (caps.cpu_quota && key == "shares" && detail::neutral_shares(field)) continue;
+            else throw std::runtime_error("unsupported resource update: cpu." + key);
+        }
+    }
+    // OCI empty cpus means no change, not expansion to the host CPU set.
+    if (!cpus.empty()) out.mask = detail::parse_cpu_list(cpus);
+    return out;
+}
+
+inline std::optional<cpuset_t> update_cpu_mask(const nlohmann::json& resources) {
+    return parse_update_resources(resources).mask;
+}
+
+// Initial placement accepts jail affinity and, under caps.cpu_quota, the CPU
+// bandwidth. Reject resource fields that
+// this runtime cannot enforce instead of starting a container with weaker
+// semantics than the OCI request. CRI-O's private RSS annotation is handled
+// separately and remains explicitly experimental.
+inline parsed_resources parse_create_resources(const nlohmann::json& config,
+                                               const resource_caps& caps = {}) {
+    if (!config.is_object()) throw std::runtime_error("invalid OCI config object");
+    if (!config.contains("linux") || config["linux"].is_null()) return {};
+    const auto& linux = config["linux"];
+    if (!linux.is_object()) throw std::runtime_error("invalid OCI linux object");
+    if (!linux.contains("resources") || linux["resources"].is_null()) return {};
+    const auto& resources = linux["resources"];
+    if (!resources.is_object()) throw std::runtime_error("invalid OCI resources object");
+
+    nlohmann::json affinity = nlohmann::json::object();
+    cpu_request cpu;
+    for (const auto& [section, value] : resources.items()) {
+        if (section == "memory" && value.is_object() && value.empty()) continue;
+        if (section != "cpu" || !value.is_object())
+            throw std::runtime_error("unsupported OCI create resource: " + section);
+        nlohmann::json cpu_section = nlohmann::json::object();
+        for (const auto& [key, field] : value.items()) {
+            if (key == "cpus" || (key == "mems" && field.is_string() && field == "")) {
+                cpu_section[key] = field;
+            } else if (key == "shares" && field.is_number_integer() && field == 2) {
+                // CRI-O serializes its minimum/default pod weight as 2.
+                // Any non-default weight requires a scheduler controller.
+                continue;
+            } else if (caps.cpu_quota && key == "shares" && detail::neutral_shares(field)) {
+                continue;
+            } else if (caps.cpu_quota && detail::parse_cpu_bandwidth_key(key, field, true, cpu)) {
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
+        affinity["cpu"] = std::move(cpu_section);
+    }
+    if (cpu.quota_us && *cpu.quota_us > 0 && !cpu.period_us)
+        throw std::runtime_error("invalid OCI create resource: cpu.quota needs cpu.period");
+    parsed_resources out;
+    out.mask = parse_update_resources(affinity).mask;
+    out.cpu = cpu;
+    return out;
+}
+
+inline std::optional<cpuset_t> create_cpu_mask(const nlohmann::json& config) {
+    return parse_create_resources(config).mask;
+}
+} // namespace ocijail
