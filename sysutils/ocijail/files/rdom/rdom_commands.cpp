#include <iostream>
#include <set>

#include "nlohmann/json.hpp"

#include "ocijail/resources_rdom.h"

namespace fs = std::filesystem;

using nlohmann::json;

namespace ocijail {

namespace {

class rdom_commands {
   public:
    explicit rdom_commands(main_app& app);

   private:
    void resources();
    void check();
    void sweep();
    void sweep(const rdom::tree& tree,
               const rdom::domain& parent,
               const std::string& path,
               json& entries);

    main_app& app_;
    std::string id_;
    std::vector<std::string> keep_;
    std::set<std::string> keep_keys_;
    bool dry_run_{false};
};

}  // namespace

void init_rdom_commands(main_app& app) {
    static rdom_commands instance{app};
}

rdom_commands::rdom_commands(main_app& app) : app_(app) {
    auto resources = app.add_subcommand(
        "resources", "Show the limits and the usage of a container");
    resources
        ->add_option("container-id", id_, "Unique identifier for the container")
        ->required();
    resources->final_callback([this] { this->resources(); });

    auto rdom = app.add_subcommand("rdom", "Commands for resource domains");
    rdom->require_subcommand(1);
    rdom->add_subcommand("check", "Show which limits the system can enforce")
        ->final_callback([this] { check(); });
    auto sweep = rdom->add_subcommand(
        "sweep",
        "Remove the resource domains of containers which don't exist any more");
    sweep->add_option("--keep", keep_, "Leave the domain of this container");
    sweep->add_flag("--dry-run", dry_run_, "Only show what would be done");
    sweep->final_callback([this] { this->sweep(); });
}

void rdom_commands::resources() {
    auto state = app_.get_runtime_state(id_);
    state.load_unlocked();
    std::cout << read_rdom(state) << "\n";
}

// This is for scripts, one name=value per line
void rdom_commands::check() {
    auto features = rdom::kernel_features();
    auto has = [&](uint64_t bits) { return (features & bits) == bits; };
    std::cout << "kernel_features=" << features << "\n"
              << "control.cpu.quota=" << has(RDOM_CAP_CPU_BANDWIDTH) << "\n"
              << "control.cpu.nested="
              << has(RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_CPU_NESTED) << "\n"
              << "control.memory.limit=" << has(RDOM_CAP_MEMORY) << "\n";
}

// Create saves the state before it makes the domain, and delete removes it
// after the domain. If we see a domain and then no state, nobody needs the
// domain, and if the container is created again it gets a new one. So we don't
// need any locks for these. What create leaves behind if it dies has a state, and is up
// to delete.
void rdom_commands::sweep(const rdom::tree& tree,
                          const rdom::domain& parent,
                          const std::string& path,
                          json& entries) {
    for (const auto& child : tree.get_children(parent)) {
        std::string key{rdom::get_key(child)};
        auto d = tree.open(parent, key, child.id);
        if (!d) {
            continue;
        }
        auto key_path = path + "/" + key;
        sweep(tree, *d, key_path, entries);

        bool exists = false;
        std::error_code ec;
        for (const auto& entry :
             fs::directory_iterator{app_.get_state_db(), ec}) {
            exists = exists || (rdom::make_key(entry.path().filename()) == key &&
                                fs::exists(entry.path() / "state.json"));
        }
        auto st = tree.get_state(*d);
        std::string action{"skipped"}, reason;
        if (exists) {
            reason = "container exists";
        } else if (keep_keys_.count(key)) {
            action = "kept";
            reason = "--keep";
        } else if (st.prisons > 0 || st.members > 0 || st.children > 0) {
            reason = "in use";
        } else {
            action = "retired";
            reason = "no such container";
            if (!dry_run_) {
                tree.retire(*d);
            }
        }
        entries.push_back(
            {{"key_path", key_path}, {"action", action}, {"reason", reason}});
    }
}

void rdom_commands::sweep() {
    for (const auto& id : keep_) {
        keep_keys_.insert(rdom::make_key(id));
    }
    json res{{"version", 1}, {"entries", json::array()}};
    if (auto tree = rdom::tree::open()) {
        auto key = rdom_database_key(app_.get_state_db());
        if (auto d = tree->open(tree->root(), key)) {
            sweep(*tree, *d, key, res["entries"]);
        }
        if (!dry_run_) {
            retire_rdom_database(*tree, app_.get_state_db());
        }
    }
    std::cout << res << "\n";
}

}  // namespace ocijail
