#include "ocijail/rdom_cmd.h"

#include <errno.h>
#include <sys/cpuset.h>
#include <sys/param.h>

#include <iostream>

#include "ocijail/rdom_runtime.h"

namespace fs = std::filesystem;

namespace ocijail {

namespace {

std::optional<std::string> jail_cpus(int jid) {
    cpuset_t mask;
    CPU_ZERO(&mask);
    if (::cpuset_getaffinity(CPU_LEVEL_WHICH, CPU_WHICH_JAIL, jid,
                             sizeof(mask), &mask) < 0)
        return std::nullopt;
    std::vector<int> cpus;
    for (int i = 0; i < CPU_SETSIZE; i++)
        if (CPU_ISSET(i, &mask)) cpus.push_back(i);
    return rdom::format_cpu_ranges(cpus);
}

[[noreturn]] void fail(int e, const std::string& what) {
    throw std::system_error(e, std::system_category(), what);
}

}  // namespace

void rdom_commands::init(main_app& app) {
    static rdom_commands instance{app};
}

rdom_commands::rdom_commands(main_app& app) : app_(app) {
    auto res = app.add_subcommand(
        "resources",
        "Read the resource domain of a container (or, with --pod, of a pod "
        "sandbox) as JSON; read only");
    res->add_option("container-id", id_,
                    "Container identifier, or the pod key with --pod")
        ->required();
    res->add_flag("--pod", pod_, "Read the pod domain named by the sandbox id");
    res->final_callback([this] { run_resources(); });

    auto rd = app.add_subcommand("rdom", "Resource domain maintenance");
    rd->require_subcommand(1);
    auto sw = rd->add_subcommand(
        "sweep",
        "Retire resource domains that belong to no container and no create in "
        "progress");
    sw->add_option("--keep", keep_, "Sandbox ids the runtime manager knows")
        ->expected(-1);
    sw->add_flag("--dry-run", dry_run_, "Report what would be retired");
    sw->final_callback([this] { run_sweep(); });
    auto ck = rd->add_subcommand(
        "check",
        "Report the resource-domain features of this runtime and its kernel as "
        "key=value lines; fails if the kernel lacks a bit an enforced control "
        "needs (never, while nothing is enforced)");
    ck->final_callback([this] { run_check(); });
}

void rdom_commands::run_resources() {
    using namespace rdom;
    if (id_.empty() || id_ == "." || id_ == ".." ||
        id_.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") !=
            id_.npos)
        throw std::runtime_error("invalid container identifier");

    json rb;
    if (pod_) {
        int err = 0;
        auto dev = open_real_device(&err);
        if (!dev) fail(err, "opening /dev/rdom");
        client c(*dev);
        chain_t chain;
        const int e = read_pod_chain(c, id_, &chain);
        if (e != 0) fail(e, "reading the pod domain");
        json st = json::object();
        st["rdom"] = {{"phase", "ready"},
                      {"key_path", std::string(runtime_root_key) + "/" + id_},
                      {"id", chain.front().info.id}};
        rb = build_readback(id_, st, chain, std::nullopt, "live");
        std::cout << rb << "\n";
        return;
    }

    auto state = app_.get_runtime_state(id_);
    if (!state.exists()) throw std::runtime_error("container not found");
    // Read only: state.json is replaced atomically, so no lock is taken and a
    // reader never blocks a create or a stop.
    state.load();
    const json& st = state.json_state();
    if (!has_record(st)) {
        rb = build_readback(id_, st, {}, std::nullopt, "live");
    } else {
        std::optional<std::string> cpus;
        if (state_has_jail(st)) cpus = jail_cpus(st["jid"].get<int>());
        int err = 0;
        auto dev = open_real_device(&err);
        chain_t chain;
        int e = dev ? 0 : err;
        if (dev) {
            client c(*dev);
            e = read_chain(c, st["rdom"], &chain);
        }
        if (e == 0) {
            rb = build_readback(id_, st, chain, cpus, "live");
        } else if (e == ENOENT || e == ESTALE) {
            // The domain is gone: the last persisted readback, never an error
            // and never stale data presented as live (source says "final").
            const fs::path final_path =
                fs::path(st.value("bundle", std::string{})) / "rdom-final.json";
            std::ifstream in(final_path);
            if (in) {
                in >> rb;
            } else {
                rb = build_readback(id_, st, {}, cpus, "gone");
            }
        } else {
            fail(e, "reading the container domain");
        }
    }
    std::cout << rb << "\n";
}

void rdom_commands::run_check() {
    using namespace rdom;
    bool ok = false;
    for (const auto& line : check_lines(current_features(), &ok))
        std::cout << line << "\n";
    if (!ok)
        throw std::runtime_error(
            "the kernel lacks a resource-domain feature an enforced control needs");
}

void rdom_commands::run_sweep() {
    using namespace rdom;
    int err = 0;
    auto dev = open_real_device(&err);
    if (!dev) {
        if (err == ENOENT) {
            // A kernel without rdom: nothing can be orphaned.
            std::cout << json{{"version", readback_version},
                              {"rdom", "unavailable"},
                              {"errno", err}}
                      << "\n";
            return;
        }
        fail(err, "opening /dev/rdom");
    }
    client c(*dev);
    sweep_options opts;
    opts.state_db = app_.get_state_db();
    opts.keep.insert(keep_.begin(), keep_.end());
    opts.dry_run = dry_run_;
    sweep_report rep;
    const int e = sweep(c, opts, &rep);
    std::cout << to_json(rep) << "\n";
    if (e != 0) fail(e, "sweeping resource domains");
    for (const auto& ent : rep.entries)
        if (ent.action != "kept")
            app_.log() << "rdom sweep: " << ent.key_path << ": " << ent.action
                       << ": " << ent.reason;
}

}  // namespace ocijail
