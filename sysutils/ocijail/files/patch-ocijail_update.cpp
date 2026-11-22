--- /dev/null
+++ ocijail/update.cpp
@@ -0,0 +1,51 @@
+#include "ocijail/update.h"
+#include "ocijail/update_resources.h"
+#include "ocijail/jail.h"
+
+namespace ocijail {
+void update::init(main_app& app) { static update instance{app}; }
+
+update::update(main_app& app) : app_(app) {
+    auto sub = app.add_subcommand("update", "Update container CPU affinity");
+    sub->add_option("container-id", id_, "Container identifier")->required();
+    sub->add_option("--resources,-r", resources_, "OCI resources JSON file, or - for stdin")->required();
+    sub->final_callback([this] { run(); });
+}
+
+void update::run() {
+    if (id_.empty() || id_ == "." || id_ == ".." ||
+        id_.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") != id_.npos)
+        throw std::runtime_error("invalid container identifier");
+    nlohmann::json resources;
+    if (resources_ == "-") resources = nlohmann::json::parse(std::cin);
+    else {
+        std::ifstream input(resources_);
+        if (!input) throw std::runtime_error("cannot open resources file");
+        resources = nlohmann::json::parse(input);
+    }
+    auto mask = update_cpu_mask(resources);
+    auto state = app_.get_runtime_state(id_);
+    if (!state.exists()) throw std::runtime_error("container not found");
+    auto lock = state.lock();
+    state.load();
+    state.check_status();
+    if (state["status"] != "created" && state["status"] != "running")
+        throw std::runtime_error("container must be created or running");
+    const int jid = state["jid"].get<int>();
+    if (jid <= 0) throw std::runtime_error("invalid container jail ID");
+    auto name = id_;
+    if (state.contains("parent_jail"))
+        name = state["parent_jail"].get<std::string>() + "." + name;
+    if (jail::find(name).jid() != jid)
+        throw std::runtime_error("container jail identity changed");
+    if (!mask) return;
+    // A single kernel operation updates the jail and all descendant processes.
+    // The kernel validates the parent mask and rolls back on failure; do not
+    // emulate this by walking PIDs, which would race with fork and exec.
+    if (::cpuset_setaffinity(CPU_LEVEL_WHICH, CPU_WHICH_JAIL, jid,
+                            sizeof(*mask), &*mask) < 0)
+        throw std::system_error(errno, std::system_category(), "updating jail CPU affinity");
+    // Kernel state is authoritative. No fallible state-file write follows the
+    // successful syscall; resources are not a persisted runtime-state field.
+}
+} // namespace ocijail
