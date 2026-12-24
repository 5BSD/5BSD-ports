// The runtime-side rules around rdom domains: the state record, the stop
// record, the readback JSON, the final readback at the first stopped `state`,
// and the sweep (design kubernetes-e5-runtime-enforcement.md, 3.4, 3.5, 4.3).
//
// The functions work on state.json objects and an rdom `client`, and are
// exercised by the unit tests with the in-process fake device.  E5-0 only
// read, probed and recorded; E5-1 adds the CPU quota in rdom_apply.h, and
// `enforce` below lists it when the kernel has the bit.
#pragma once

#include <filesystem>
#include <functional>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "nlohmann/json.hpp"

#include "ocijail/rdom_client.h"
#include "ocijail/rdom_cpu.h"

namespace ocijail::rdom {

using json = nlohmann::json;

inline constexpr int readback_version = 1;

// ---- the capability report (`ocijail features`, `ocijail rdom check`) ----
//
// What this binary can do and what the kernel it runs on has.  Reporting only:
// `enforce` lists the controls the runtime applies through resource domains and
// is empty in E5-0, so nothing here enables a limit.
struct runtime_features {
    std::vector<std::string> client{"resources", "rdom-sweep", "readback",
                                    "stop_requested"};
    std::vector<std::string> enforce;
    // OCI fields ocijail does not read, said instead of silently ignored
    // (process.oomScoreAdj: FreeBSD has no per-process OOM score).
    std::vector<std::string> ignored{"process.oomScoreAdj"};
    std::optional<uint64_t> kernel_features;  // nullopt: no rdom in the kernel
};
std::optional<uint64_t> read_kernel_features();  // sysctl kern.rdom.features
// What this kernel lets the runtime enforce (E5-1: the CPU quota).  A kernel
// without /dev/rdom or without the bit gets no capability, so the parser keeps
// rejecting the limits it cannot apply.
resource_caps caps_for_features(std::optional<uint64_t> kernel_features);
resource_caps current_caps();
runtime_features current_features();
runtime_features features_for_kernel(std::optional<uint64_t> kernel_features);
// The value of the "io.5bsd.resources.rdom" features annotation (compact JSON).
json features_json(const runtime_features& f);
// The kernel feature bits the enforced controls need ("cpu.quota":
// RDOM_CAP_CPU_BANDWIDTH, "memory.limit": RDOM_CAP_MEMORY); an unknown control
// needs a bit no kernel has (all ones), so it can never pass a check.
uint64_t needed_bits(const std::vector<std::string>& enforce);
// key=value lines of `ocijail rdom check`; *ok is whether the kernel has every
// bit the enforced controls need (always true while nothing is enforced).
std::vector<std::string> check_lines(const runtime_features& f, bool* ok);

// ---- state.json "rdom" record ------------------------------------------
//
//   "rdom": { "version":1, "phase":"intent"|"ready", "boot":[a,b],
//             "key_path":"5bsd-cri/<pod>/<ctr>", "id":N (ready),
//             "quota_us":..,"period_us":..,"mem_limit":..,"clamped":bool,
//             "oom_rule":"oomerr"|"failcnt",
//             "baseline":{"<key>":{"failcnt":n,"oomerr":n}},
//             "final":{"done":true,...} }
//
// A container created before E5 has no record, and nothing in E5-0 writes one
// (create is unchanged), so every function below is a no-op or "not present"
// for the states that exist today.

bool has_record(const json& state);
bool record_is_intent(const json& state);
// jid > 0: the jail exists.  An intent record never has one.
bool state_has_jail(const json& state);
json make_intent_record(const boot_id& boot, const std::string& key_path);
// The identity is filled in once RDOM_OPEN returned.
void make_record_ready(json& record, uint64_t id);

// ---- stop_requested (design 3.5, review 4 F3) -------------------------
//
// {"signal":n,"time":unix} at state["stop_requested"].  The first recorded
// request is kept.  The caller records only a delivered, non-zero signal.
bool stop_requested(const json& state);
// True if this call recorded it (false if a request was already recorded).
bool record_stop(json& state, int signum, int64_t now);
// The gate `ocijail kill` applies (review 4 F3): record only a non-zero signal
// that was actually delivered to a container that was running with its jail
// present (kill(2) returned 0; ESRCH, a signal-0 probe and a container already
// stopped record nothing).  kill_errno is 0 for a delivery.
bool record_stop_if_delivered(json& state, int signum, bool container_running,
                              int kill_errno, int64_t now);

// ---- readback ---------------------------------------------------------
// "0-3,8" for a list of CPU numbers (the readback's `cpus`, cpuset(1) style).
std::string format_cpu_ranges(const std::vector<int>& cpus);

struct chain_entry {
    domain_info info;
    std::optional<uint64_t> failcnt_baseline;
    // Option A's evidence (design 3.5): the own domain's mem_oomerr +
    // mem_oomerr_foreign, set by read_chain/read_pod_chain on the first entry
    // only (an ancestor's count belongs to its own processes).
    std::optional<uint64_t> oomerr;
    std::optional<uint64_t> oomerr_baseline;
};

// Container first, then every ancestor up to and including the pod domain
// (never the runtime root).  A pod readback has only the pod entry.
using chain_t = std::vector<chain_entry>;

json build_readback(const std::string& id, const json& state,
                    const chain_t& chain, std::optional<std::string> cpus,
                    const char* source);
// Resolve the chain a state record names through the device: open the key
// path component by component, expected_id on the last, and read each domain.
// Returns an errno (ENOENT, ESTALE: the domain is gone).
int read_chain(client& c, const json& record, chain_t* out);
// The domain of a pod key, read directly (no state needed).
int read_pod_chain(client& c, const std::string& pod_key, chain_t* out);

// ---- the OOM evidence (memory half of the rule, 3.5) ------------------
enum class oom_rule { oomerr, failcnt };
oom_rule rule_of(const json& record);
bool memory_evidence(const chain_t& chain, oom_rule rule);

// ---- final readback at the first stopped `state` ----------------------
using chain_source = std::function<int(const json& record, chain_t* out)>;
// Idempotent.  Returns true if the state changed (the caller saves it).  Throws
// std::system_error if a write failed; the caller must not turn that into a
// failure of `state` (log it): the next `state` retries.
bool finalize_first_stop(json& state, const std::string& id,
                         const std::filesystem::path& bundle,
                         const chain_source& source, int64_t now);

// ---- the sweep (design 3.4) -------------------------------------------
struct sweep_options {
    std::filesystem::path state_db;
    std::set<std::string> keep;  // sandbox ids CRI-O knows
    bool dry_run{false};
};
struct sweep_entry {
    std::string key_path;
    std::string action;  // "retired", "kept", "skipped"
    std::string reason;
};
struct sweep_report {
    std::vector<sweep_entry> entries;
    bool runtime_root_absent{false};
};
// Returns 0 or the errno that stopped the sweep (a domain it could not judge
// is "skipped", not an error).
int sweep(client& c, const sweep_options& opts, sweep_report* report);
json to_json(const sweep_report& report);

// The existing per-container state lock (state.lock, taken by create()) probed
// with an explicit LOCK_NB and without O_CREAT (design 3.4, review 4 F1).
class state_probe {
   public:
    enum class kind { absent, busy, free };
    static state_probe probe(const std::filesystem::path& state_db,
                             const std::string& id);
    state_probe(state_probe&&) noexcept;
    state_probe& operator=(state_probe&&) noexcept;
    state_probe(const state_probe&) = delete;
    state_probe& operator=(const state_probe&) = delete;
    ~state_probe();
    kind result() const { return kind_; }
    static state_probe none() { return state_probe{kind::absent, -1}; }

   private:
    state_probe(kind k, int fd) : kind_(k), fd_(fd) {}
    kind kind_;
    int fd_;
};

}  // namespace ocijail::rdom
