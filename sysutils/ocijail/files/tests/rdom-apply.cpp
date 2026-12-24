// Unit tests of the E5-1 CPU quota path: the resource parser (create and
// update, with and without the kernel capability) and the domain operations
// (create, update with readback and restore, retire) against the in-process
// fake device.  No kernel call, no jail, no /dev/rdom: safe on any host.
#include <errno.h>

#include <functional>
#include <string>

#include "ocijail/rdom_apply.h"
#include "ocijail/rdom_runtime.h"
#include "ocijail/update_resources.h"
#include "rdom_check.h"
#include "fake_rdom.h"

using namespace ocijail;
using namespace ocijail::rdom;
using nlohmann::json;

static const std::string POD(64, 'a');
static const std::string CTR(64, 'b');

static json cfg(const json& cpu) {
    return json{{"linux", {{"resources", {{"cpu", cpu}}}}}};
}

// The message of the exception a parse throws, "" if it does not throw.
static std::string error_of(const std::function<void()>& f) {
    try {
        f();
    } catch (const std::exception& e) {
        return e.what();
    }
    return "";
}

// RDOM_CAP_CPU_NESTED (E2N, not in dev's rdom.h yet): bit 0x8.
static constexpr uint64_t kCapCpuNested = 0x8;
static const resource_caps ON{true, false};
static const resource_caps OFF{};

static void test_create_parser_without_the_capability() {
    // The pre-E5-1 behaviour is unchanged: neutral values pass, a real quota
    // is rejected, never accepted and dropped.
    auto neutral = parse_create_resources(
        cfg({{"shares", 2}, {"quota", -1}, {"period", 100000}}), OFF);
    CHECK(neutral.cpu.empty());
    CHECK_EQ(error_of([] { parse_create_resources(cfg({{"quota", 50000}}), OFF); }),
             std::string("unsupported OCI create resource: cpu.quota"));
    CHECK_EQ(error_of([] { parse_create_resources(cfg({{"period", 50000}}), OFF); }),
             std::string("unsupported OCI create resource: cpu.period"));
    CHECK_EQ(error_of([] { parse_create_resources(cfg({{"shares", 102}}), OFF); }),
             std::string("unsupported OCI create resource: cpu.shares"));
    // shares 0 stays a rejection without the capability (as before).
    CHECK(!error_of([] { parse_create_resources(cfg({{"shares", 0}}), OFF); }).empty());
    // The compatibility wrapper cannot carry a quota at all.
    CHECK(!error_of([] { create_cpu_mask(cfg({{"quota", 50000}, {"period", 100000}})); }).empty());
    CHECK(!error_of([] { update_cpu_mask(json{{"cpu", {{"quota", 50000}}}}); }).empty());
}

static void test_create_parser_with_the_capability() {
    auto r = parse_create_resources(cfg({{"quota", 50000}, {"period", 100000}, {"shares", 2}}), ON);
    CHECK(r.cpu.quota_us && *r.cpu.quota_us == 50000);
    CHECK(r.cpu.period_us && *r.cpu.period_us == 100000);
    CHECK(!r.mask);
    // Unlimited, with and without a period.
    r = parse_create_resources(cfg({{"quota", -1}, {"period", 100000}}), ON);
    CHECK(r.cpu.quota_us && *r.cpu.quota_us == -1);
    r = parse_create_resources(cfg({{"quota", -1}}), ON);
    CHECK(r.cpu.quota_us && *r.cpu.quota_us == -1 && !r.cpu.period_us);
    // A period alone is remembered, not an error.
    r = parse_create_resources(cfg({{"period", 20000}}), ON);
    CHECK(!r.cpu.quota_us && r.cpu.period_us && *r.cpu.period_us == 20000);
    // Boundaries (microseconds).
    CHECK(error_of([] { parse_create_resources(cfg({{"quota", 999}, {"period", 100000}}), ON); })
              .find("cpu.quota 999") != std::string::npos);
    CHECK(error_of([] { parse_create_resources(cfg({{"quota", 0}, {"period", 100000}}), ON); })
              .find("cpu.quota 0") != std::string::npos);
    CHECK(error_of([] { parse_create_resources(cfg({{"quota", -2}, {"period", 100000}}), ON); })
              .find("cpu.quota -2") != std::string::npos);
    CHECK(!error_of([] { parse_create_resources(cfg({{"quota", 1000}, {"period", 1000}}), ON); }).empty() == false);
    CHECK(error_of([] { parse_create_resources(cfg({{"quota", 5000}, {"period", 999}}), ON); })
              .find("cpu.period 999") != std::string::npos);
    CHECK(error_of([] { parse_create_resources(cfg({{"quota", 5000}, {"period", 1000001}}), ON); })
              .find("cpu.period 1000001") != std::string::npos);
    CHECK(!error_of([] { parse_create_resources(cfg({{"quota", 5000}, {"period", 1000000}}), ON); }).empty() == false);
    // A finite quota needs its period at create: explicit, not a guess.
    CHECK_EQ(error_of([] { parse_create_resources(cfg({{"quota", 50000}}), ON); }),
             std::string("invalid OCI create resource: cpu.quota needs cpu.period"));
    // Types.
    CHECK(!error_of([] { parse_create_resources(cfg({{"quota", "50000"}, {"period", 100000}}), ON); }).empty());
    CHECK(!error_of([] { parse_create_resources(cfg({{"quota", 5000.5}, {"period", 100000}}), ON); }).empty());
    // A quota beyond int64 saturates (the domain layer clamps it): not wrapped negative.
    json big = cfg({{"period", 100000}});
    big["linux"]["resources"]["cpu"]["quota"] = uint64_t{18446744073709551615ULL};
    r = parse_create_resources(big, ON);
    CHECK(r.cpu.quota_us && *r.cpu.quota_us == INT64_MAX);
    // Placement still works next to the quota.
    r = parse_create_resources(cfg({{"cpus", "0-1"}, {"quota", 5000}, {"period", 10000}}), ON);
    CHECK(r.mask && CPU_ISSET(0, &*r.mask) && CPU_ISSET(1, &*r.mask) && !CPU_ISSET(2, &*r.mask));
}

static void test_the_other_gates_stay() {
    // Weight, realtime, idle, burst, memory and the other sections stay
    // rejected, with the capability on.
    for (const char* key : {"realtimeRuntime", "realtimePeriod", "idle", "burst"})
        CHECK(!error_of([&] { parse_create_resources(cfg({{key, 1}}), ON); }).empty());
    CHECK_EQ(error_of([] { parse_create_resources(cfg({{"shares", 102}}), ON); }),
             std::string("unsupported OCI create resource: cpu.shares"));
    CHECK_EQ(error_of([] { parse_create_resources(cfg({{"mems", "0"}}), ON); }),
             std::string("unsupported OCI create resource: cpu.mems"));
    // Memory: an empty object (CRI-O emits it) is fine, a limit is not.
    json mem = json{{"linux", {{"resources", {{"memory", {{"limit", 67108864}}}}}}}};
    CHECK(error_of([&] { parse_create_resources(mem, ON); })
              .find("RDOM_CAP_MEMORY is unavailable") != std::string::npos);
    mem = json{{"linux", {{"resources", {{"memory", json::object()}}}}}};
    CHECK(!error_of([&] { parse_create_resources(mem, ON); }).size());
    for (const char* sect : {"pids", "blockIO", "hugepageLimits", "unified", "network", "devices"})
        CHECK(!error_of([&] {
                   parse_create_resources(json{{"linux", {{"resources", {{sect, json::object()}}}}}}, ON);
               }).empty());
}

static void test_update_parser() {
    auto r = parse_update_resources(json{{"cpu", {{"quota", 20000}, {"period", 50000}, {"cpus", "0"}}},
                                         {"memory", json::object()}},
                                    ON);
    CHECK(r.cpu.quota_us && *r.cpu.quota_us == 20000);
    CHECK(r.cpu.period_us && *r.cpu.period_us == 50000);
    CHECK(r.mask && CPU_ISSET(0, &*r.mask));
    // Zero is "no change" on update (CRI zero is unset), for both fields.
    r = parse_update_resources(json{{"cpu", {{"quota", 0}, {"period", 0}, {"shares", 0}}}}, ON);
    CHECK(r.cpu.empty() && !r.mask);
    r = parse_update_resources(json{{"cpu", {{"quota", -1}}}}, ON);
    CHECK(r.cpu.quota_us && *r.cpu.quota_us == -1);
    // A period alone applies to the live quota (resolved by the caller).
    r = parse_update_resources(json{{"cpu", {{"period", 20000}}}}, ON);
    CHECK(!r.cpu.quota_us && r.cpu.period_us && *r.cpu.period_us == 20000);
    CHECK(!error_of([] { parse_update_resources(json{{"cpu", {{"quota", 500}}}}, ON); }).empty());
    CHECK(!error_of([] { parse_update_resources(json{{"cpu", {{"period", 500}}}}, ON); }).empty());
    CHECK(!error_of([] { parse_update_resources(json{{"cpu", {{"shares", 102}}}}, ON); }).empty());
    CHECK(!error_of([] { parse_update_resources(json{{"memory", {{"limit", 1 << 26}}}}, ON); }).empty());
    // Without the capability: as before.
    CHECK_EQ(error_of([] { parse_update_resources(json{{"cpu", {{"quota", 20000}}}}, OFF); }),
             std::string("unsupported resource update: cpu.quota"));
    CHECK_EQ(error_of([] { parse_update_resources(json{{"cpu", {{"shares", 2}}}}, OFF); }),
             std::string("unsupported resource update: cpu.shares"));
}

static void test_capability_from_the_kernel_bits() {
    CHECK(!caps_for_features(std::nullopt).cpu_quota);           // no rdom at all
    CHECK(!caps_for_features(uint64_t{0}).cpu_quota);
    CHECK(caps_for_features(uint64_t{RDOM_CAP_CPU_BANDWIDTH}).cpu_quota);
    CHECK(caps_for_features(uint64_t{RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_MEMORY | kCapCpuNested}).cpu_quota);
    CHECK(caps_for_features(uint64_t{RDOM_CAP_MEMORY}).memory_limit);
    CHECK(!caps_for_features(uint64_t{0}).memory_limit);
    // The memory and nested bits alone enable no CPU policy.
    CHECK(!caps_for_features(uint64_t{RDOM_CAP_MEMORY}).cpu_quota);
    CHECK(!caps_for_features(uint64_t{kCapCpuNested}).cpu_quota);
}

static void test_memory_parser_is_feature_gated() {
    const auto config = [](const json& memory) {
        return json{{"linux", {{"resources", {{"memory", memory}}}}}};
    };
    CHECK(!parse_create_resources(config({{"limit", 0}}), OFF).memory.limit_bytes);
    CHECK(error_of([&] { parse_create_resources(config({{"limit", 67108864}}), OFF); })
              .find("RDOM_CAP_MEMORY") != std::string::npos);
    resource_caps memory_on;
    memory_on.memory_limit = true;
    auto parsed = parse_create_resources(config({{"limit", 67108864}}), memory_on);
    CHECK(parsed.memory.limit_bytes && *parsed.memory.limit_bytes == 67108864);
    CHECK(!parse_create_resources(config({{"limit", -1}}), memory_on).memory.limit_bytes);
    CHECK(!error_of([&] { parse_create_resources(config({{"limit", uint64_t{1} << 63}}), memory_on); }).empty());
    CHECK(!error_of([&] { parse_create_resources(config({{"swap", 67108864}}), memory_on); }).empty());

    auto update = parse_update_resources(json{{"memory", {{"limit", 67108864}}}}, memory_on);
    CHECK(update.memory.limit_bytes && *update.memory.limit_bytes == 67108864);
    CHECK(!parse_update_resources(json{{"memory", {{"limit", 0}}}}, memory_on).memory.limit_bytes);
    auto clear = parse_update_resources(json{{"memory", {{"limit", -1}}}}, memory_on);
    CHECK(clear.memory.limit_bytes && *clear.memory.limit_bytes == -1);
    CHECK(error_of([&] { parse_update_resources(json{{"memory", {{"limit", -1}}}}, OFF); })
              .find("RDOM_CAP_MEMORY") != std::string::npos);
    CHECK(error_of([&] { parse_update_resources(json{{"memory", {{"limit", 67108864}}}}, OFF); })
              .find("RDOM_CAP_MEMORY") != std::string::npos);
}

// E5-2: nested quotas need BOTH bits.  The nested bit alone enables nothing, and
// a kernel with the bandwidth bit only keeps the E5-1 behaviour (one quota per
// chain), so a consumer never takes a one-level kernel for a nesting one.
static void test_nested_capability_needs_both_bits() {
    CHECK(!caps_for_features(std::nullopt).cpu_nested);
    CHECK(!caps_for_features(uint64_t{0}).cpu_nested);
    CHECK(!caps_for_features(uint64_t{RDOM_CAP_CPU_BANDWIDTH}).cpu_nested);
    CHECK(!caps_for_features(uint64_t{kCapCpuNested}).cpu_nested);
    CHECK(!caps_for_features(uint64_t{RDOM_CAP_MEMORY | kCapCpuNested}).cpu_nested);
    CHECK(caps_for_features(uint64_t{RDOM_CAP_CPU_BANDWIDTH | kCapCpuNested}).cpu_nested);
    CHECK(caps_for_features(uint64_t{RDOM_CAP_CPU_BANDWIDTH | kCapCpuNested}).cpu_quota);
    CHECK(caps_for_features(uint64_t{RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_MEMORY | kCapCpuNested}).cpu_nested);
}

// `ocijail features` lists cpu.nested only when the capability holds, and the
// check names the bits it needs (kernel_features is the number of the sysctl).
static void test_features_list_nested_only_with_both_bits() {
    runtime_features f;
    f.kernel_features = RDOM_CAP_CPU_BANDWIDTH;
    bool ok = false;
    f.enforce = {"cpu.quota", "cpu.nested"};
    auto lines = check_lines(f, &ok);
    CHECK(!ok);  // the runtime says it nests, the kernel cannot
    f.kernel_features = RDOM_CAP_CPU_BANDWIDTH | kCapCpuNested;
    lines = check_lines(f, &ok);
    CHECK(ok);
    CHECK_EQ(needed_bits({"cpu.nested"}), uint64_t{RDOM_CAP_CPU_BANDWIDTH | kCapCpuNested});
    CHECK_EQ(needed_bits({"cpu.quota", "cpu.nested"}),
             uint64_t{RDOM_CAP_CPU_BANDWIDTH | kCapCpuNested});
    // The runtime lists what it applies on THIS kernel.
    auto listed = [](uint64_t bits) {
        runtime_features g = features_for_kernel(bits);
        return g.enforce;
    };
    CHECK_EQ(listed(RDOM_CAP_CPU_BANDWIDTH), (std::vector<std::string>{"cpu.quota"}));
    CHECK_EQ(listed(RDOM_CAP_CPU_BANDWIDTH | kCapCpuNested),
             (std::vector<std::string>{"cpu.quota", "cpu.nested"}));
    CHECK(listed(kCapCpuNested).empty());
    CHECK(listed(0).empty());
}

// ---- domain operations ---------------------------------------------------

struct world {
    fake_device dev;
    client c{dev};
    handle root;
    world() { CHECK_EQ(c.open_root(&root), 0); }
    // The infra container's pod domain.
    uint64_t make_pod() {
        created_domain pod;
        std::string msg;
        CHECK_EQ(create_domain(c, root, make_target(POD, "", 0), {}, &pod, &msg), 0);
        return pod.id;
    }
};

static cpu_request req(int64_t q, uint64_t p) {
    cpu_request r;
    r.quota_us = q;
    if (p != 0) r.period_us = p;
    return r;
}

static memory_request memreq(int64_t bytes) {
    memory_request r;
    r.limit_bytes = bytes;
    return r;
}

static void test_key_fits() {
    CHECK(key_fits(std::string(64, 'a')));
    CHECK(key_fits("a"));
    CHECK(key_fits("web-1.2_x"));
    CHECK(!key_fits(""));
    CHECK(!key_fits(std::string(65, 'a')));
    CHECK(!key_fits("a/b"));
    CHECK(!key_fits(std::string("a\0b", 3)));
}

static void test_target() {
    auto t = make_target(CTR, POD, 7);
    CHECK_EQ(join_key_path(t.path), std::string("5bsd-cri/") + POD + "/" + CTR);
    CHECK_EQ(t.pod_id, uint64_t{7});
    t = make_target(POD, "", 0);
    CHECK_EQ(join_key_path(t.path), std::string("5bsd-cri/") + POD);
    CHECK_EQ(t.pod_id, uint64_t{0});
}

static void test_create_infra_and_container() {
    world w;
    const uint64_t pod_id = w.make_pod();
    // The pod domain exists, unlimited: E5-1 applies no pod quota.
    auto* pod = w.dev.find("5bsd-cri/" + POD);
    CHECK(pod != nullptr && !pod->cpu_has);

    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(50000, 100000), &d, &msg), 0);
    auto* dd = w.dev.find("5bsd-cri/" + POD + "/" + CTR);
    CHECK(dd != nullptr && dd->cpu_has);
    CHECK_EQ(dd->cpu_quota, uint64_t{50000} * 1000);
    CHECK_EQ(dd->cpu_period, uint64_t{100000} * 1000);
    CHECK(!d.clamped);
    CHECK_EQ(d.id, dd->id);
    // The pod stays unlimited (only one quota per chain on dev E2).
    CHECK(!pod->cpu_has);

    // An unlimited container makes a domain and no quota.
    const std::string c2(64, 'c');
    created_domain u;
    CHECK_EQ(create_domain(w.c, w.root, make_target(c2, POD, pod_id), req(-1, 100000), &u, &msg), 0);
    CHECK(!w.dev.find("5bsd-cri/" + POD + "/" + c2)->cpu_has);
    created_domain none;
    const std::string c3(64, 'd');
    CHECK_EQ(create_domain(w.c, w.root, make_target(c3, POD, pod_id), cpu_request{}, &none, &msg), 0);
    CHECK(!w.dev.find("5bsd-cri/" + POD + "/" + c3)->cpu_has);
}

static void test_create_memory_is_applied_or_fails_closed() {
    world w;
    const uint64_t pod_id = w.make_pod();
    const unsigned base = w.dev.count();
    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id),
                           cpu_request{}, &d, &msg, resource_caps{}, memreq(64 << 20)),
             EOPNOTSUPP);
    CHECK_EQ(w.dev.count(), base);  // reject before creating a domain

    resource_caps memory_caps;
    memory_caps.memory_limit = true;
    w.dev.memory_supported = true;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id),
                           cpu_request{}, &d, &msg, memory_caps, memreq(64 << 20)), 0);
    auto* live = w.dev.find("5bsd-cri/" + POD + "/" + CTR);
    CHECK(live != nullptr);
    CHECK_EQ(live->mem_limit, uint64_t{64} << 20);
    CHECK_EQ(d.memory_limit, uint64_t{64} << 20);
    CHECK_EQ(memory_record_fields(d.memory_limit)["mem_limit"].get<uint64_t>(),
             uint64_t{64} << 20);

    const std::string c2(64, 'c');
    created_domain refused;
    w.dev.memory_supported = false;
    const unsigned before = w.dev.count();
    CHECK_EQ(create_domain(w.c, w.root, make_target(c2, POD, pod_id),
                           cpu_request{}, &refused, &msg, memory_caps, memreq(32 << 20)),
             EOPNOTSUPP);
    CHECK_EQ(w.dev.count(), before);  // late policy refusal retires the new domain
}

static void test_memory_update_verifies_and_restores() {
    world w;
    const uint64_t pod_id = w.make_pod();
    resource_caps memory_caps;
    memory_caps.memory_limit = true;
    w.dev.memory_supported = true;
    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id),
                           cpu_request{}, &d, &msg, memory_caps, memreq(64 << 20)), 0);
    json record = make_intent_record(w.c.boot(), "5bsd-cri/" + POD + "/" + CTR);
    make_record_ready(record, d.id);
    record.update(memory_record_fields(d.memory_limit));
    const json before = record;

    memory_snapshot snapshot;
    CHECK_EQ(update_memory(w.c, record, memreq(32 << 20), &msg, nullptr, &snapshot), 0);
    CHECK(snapshot.valid && snapshot.limit == (uint64_t{64} << 20));
    auto* live = w.dev.find("5bsd-cri/" + POD + "/" + CTR);
    CHECK(live != nullptr && live->mem_limit == (uint64_t{32} << 20));
    CHECK_EQ(record["mem_limit"].get<uint64_t>(), uint64_t{32} << 20);

    live->mem_committed = uint64_t{40} << 20;
    CHECK_EQ(update_memory(w.c, record, memreq(16 << 20), &msg), EBUSY);
    CHECK(msg.find("41943040") != std::string::npos);
    CHECK_EQ(live->mem_limit, uint64_t{32} << 20);
    live->mem_committed = 0;

    memory_snapshot applied;
    const json record_before = record;
    CHECK_EQ(update_memory(w.c, record, memreq(48 << 20), &msg, nullptr, &applied), 0);
    CHECK_EQ(live->mem_limit, uint64_t{48} << 20);
    CHECK_EQ(restore_memory(w.c, record, record_before, applied, &msg), 0);
    CHECK_EQ(live->mem_limit, uint64_t{32} << 20);
    CHECK_EQ(record, record_before);
    CHECK_EQ(update_memory(w.c, record, memreq(-1), &msg), 0);
    CHECK_EQ(live->mem_limit, RDOM_MEM_UNLIMITED);
    CHECK_EQ(record["mem_limit"].get<uint64_t>(), RDOM_MEM_UNLIMITED);
    CHECK_EQ(restore_memory(w.c, record, before, memory_snapshot{}, &msg), EINVAL);
}

static std::optional<uint64_t> one_swap_device() { return uint64_t{1}; }
static std::optional<uint64_t> no_swap_device() { return uint64_t{0}; }
static std::optional<uint64_t> unreadable_swap() { return std::nullopt; }

// E5-3 review 1 L6: an EBUSY says which of its two causes it was.
static void test_memory_busy_names_the_swap_rule() {
    CHECK(describe_memory_busy(64, true, 2, 0, 0).find("swap is configured (vm.nswapdev 2)") !=
          std::string::npos);
    const auto usage = describe_memory_busy(64, false, 2, 100, 7);
    CHECK(usage.find("swap") == std::string::npos);  // not a first limit: swap is not the cause
    CHECK(usage.find("committed 100 + reserved 7") != std::string::npos);
    CHECK(describe_memory_busy(64, true, std::nullopt, 0, 0).find("vm.nswapdev unreadable") !=
          std::string::npos);
    CHECK(describe_memory_busy(64, true, 0, 5, 0).find("swap") == std::string::npos);

    // Create: a new domain's first limit while swap is configured.
    world w;
    const uint64_t pod_id = w.make_pod();
    resource_caps memory_caps;
    memory_caps.memory_limit = true;
    w.dev.memory_supported = true;
    w.dev.nswapdev = 1;
    const unsigned base = w.dev.count();
    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), cpu_request{}, &d, &msg,
                           memory_caps, memreq(64 << 20), one_swap_device),
             EBUSY);
    CHECK(msg.find("swap is configured") != std::string::npos);
    CHECK_EQ(w.dev.count(), base);  // retired

    // Update: unlimited to finite while swap is configured.
    w.dev.nswapdev = 0;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), cpu_request{}, &d, &msg,
                           memory_caps), 0);
    json record = make_intent_record(w.c.boot(), "5bsd-cri/" + POD + "/" + CTR);
    make_record_ready(record, d.id);
    w.dev.nswapdev = 1;
    msg.clear();
    CHECK_EQ(update_memory(w.c, record, memreq(64 << 20), &msg, nullptr, nullptr, one_swap_device),
             EBUSY);
    CHECK(msg.find("swap is configured") != std::string::npos);
    msg.clear();
    CHECK_EQ(update_memory(w.c, record, memreq(64 << 20), &msg, nullptr, nullptr, unreadable_swap),
             EBUSY);
    CHECK(msg.find("vm.nswapdev unreadable") != std::string::npos);
    w.dev.nswapdev = 0;
    CHECK_EQ(update_memory(w.c, record, memreq(64 << 20), &msg, nullptr, nullptr, no_swap_device), 0);
    // A lowering below the usage is not blamed on swap.
    auto* live = w.dev.find("5bsd-cri/" + POD + "/" + CTR);
    live->mem_committed = uint64_t{40} << 20;
    live->mem_reserved = uint64_t{1} << 20;
    msg.clear();
    CHECK_EQ(update_memory(w.c, record, memreq(32 << 20), &msg, nullptr, nullptr, one_swap_device),
             EBUSY);
    CHECK(msg.find("swap") == std::string::npos);
    CHECK(msg.find("committed 41943040 + reserved 1048576") != std::string::npos);
    // The fake compares committed + reserved, as rdom_mem_set_limit() does (L10).
    live->mem_committed = uint64_t{32} << 20;
    CHECK_EQ(update_memory(w.c, record, memreq(32 << 20), &msg), EBUSY);
    live->mem_reserved = 0;
    CHECK_EQ(update_memory(w.c, record, memreq(32 << 20), &msg), 0);
}

// E5-3 review 1 H3: the rollback of a failed update restores each knob on its
// own and keeps the record saying what the kernel holds.  Red on the review's
// code: update.cpp assigned the CPU restore's result over the memory restore's,
// so case "memory EBUSY" returned 0 with "resource policies restored" and saved
// the record from before (128 MiB) while the kernel kept 256 MiB.
static void test_rollback_restores_each_knob_independently() {
    const uint64_t MiB = uint64_t{1} << 20;
    for (int shape = 0; shape < 4; shape++) {
        world w;
        const uint64_t pod_id = w.make_pod();
        resource_caps caps;
        caps.cpu_quota = true;
        caps.memory_limit = true;
        w.dev.memory_supported = true;
        created_domain d;
        std::string msg;
        CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(50000, 100000), &d,
                               &msg, caps, memreq(128 << 20)), 0);
        json record = make_intent_record(w.c.boot(), "5bsd-cri/" + POD + "/" + CTR);
        make_record_ready(record, d.id);
        record.update(cpu_record_fields(req(50000, 100000), false));
        record.update(memory_record_fields(d.memory_limit));
        const json before = record;
        auto* dom = w.dev.find("5bsd-cri/" + POD + "/" + CTR);
        cpu_snapshot cs;
        memory_snapshot ms;
        CHECK_EQ(update_cpu(w.c, record, req(200000, 100000), &msg, nullptr, &cs), 0);
        CHECK_EQ(update_memory(w.c, record, memreq(256 << 20), &msg, nullptr, &ms), 0);
        CHECK_EQ(dom->mem_limit, 256 * MiB);
        if (shape == 1) dom->mem_committed = 200 * MiB;  // the old 128 MiB no longer fits
        if (shape == 2) w.dev.ule = false;               // the CPU restore fails
        bool save = false;
        msg.clear();
        const int e = rollback_update(w.c, record, before, cs, ms, &msg, &save);
        switch (shape) {
            case 0:  // both restored
                CHECK_EQ(e, 0);
                CHECK(save);
                CHECK(record == before);
                CHECK_EQ(msg, std::string("memory limit restored; CPU quota restored"));
                CHECK_EQ(dom->mem_limit, 128 * MiB);
                CHECK_EQ(dom->cpu_quota, uint64_t{50000000});
                break;
            case 1:  // memory restore EBUSY (three tries), CPU restored
                CHECK_EQ(e, EBUSY);
                CHECK(save);
                CHECK(msg.find("restoring the memory limit failed") != std::string::npos);
                CHECK(msg.find("CPU quota restored") != std::string::npos);
                CHECK(msg.find("the state records it") != std::string::npos);
                CHECK_EQ(dom->mem_limit, 256 * MiB);  // what the kernel holds...
                CHECK_EQ(jint(record["mem_limit"]), int64_t(256 * MiB));  // ...the record says
                CHECK_EQ(jint(record["quota_us"]), int64_t{50000});
                CHECK_EQ(dom->cpu_quota, uint64_t{50000000});
                break;
            case 2:  // CPU restore fails, memory restored
                CHECK_EQ(e, EOPNOTSUPP);
                CHECK(save);
                CHECK(msg.find("memory limit restored") != std::string::npos);
                CHECK(msg.find("restoring the CPU quota failed") != std::string::npos);
                CHECK_EQ(dom->mem_limit, 128 * MiB);
                CHECK_EQ(jint(record["mem_limit"]), int64_t(128 * MiB));
                CHECK_EQ(jint(record["quota_us"]), int64_t{200000});  // the kernel kept it
                CHECK_EQ(jint(record["period_us"]), int64_t{100000});
                break;
            case 3: {  // the domain is gone: nothing to restore, the state left alone
                handle rt, ph;
                w.c.open_key(w.root, runtime_root_key, false, 0, &rt);
                w.c.open_key(rt, POD, false, 0, &ph);
                w.c.retire(ph, pod_id);
                break;
            }
        }
        if (shape == 3) {
            msg.clear();
            const int g = rollback_update(w.c, record, before, cs, ms, &msg, &save);
            CHECK(g != 0);
            CHECK(!save);
            CHECK(msg.find("the state file is left as it was") != std::string::npos);
        }
    }
    // Nothing changed (the first knob failed before any change): nothing to undo.
    world w;
    json rec = make_intent_record(w.c.boot(), "5bsd-cri/" + POD);
    make_record_ready(rec, 2);
    bool save = false;
    std::string msg;
    CHECK_EQ(rollback_update(w.c, rec, rec, cpu_snapshot{}, memory_snapshot{}, &msg, &save), 0);
    CHECK(save);
}

static void test_create_clamps_and_says_so() {
    world w;
    const uint64_t pod_id = w.make_pod();
    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(INT64_MAX, 100000), &d, &msg), 0);
    CHECK(d.clamped);
    CHECK_EQ(w.dev.find("5bsd-cri/" + POD + "/" + CTR)->cpu_quota, uint64_t{RDOM_CPU_QUOTA_MAX});
    auto fields = cpu_record_fields(req(INT64_MAX, 100000), d.clamped);
    CHECK(fields["clamped"].get<bool>());
}

static void test_create_failures_leave_nothing() {
    world w;
    const uint64_t pod_id = w.make_pod();
    const unsigned base = w.dev.count();
    std::string msg;
    created_domain d;
    // Invalid values are refused before any domain exists.
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(500, 100000), &d, &msg), EINVAL);
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(5000, 999), &d, &msg), EINVAL);
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(5000, 0), &d, &msg), EINVAL);
    CHECK_EQ(w.dev.count(), base);
    // A pod that does not match the infra jail's domain.
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id + 100), req(5000, 10000), &d, &msg), EINVAL);
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id - 1), req(5000, 10000), &d, &msg), ESTALE);
    CHECK(msg.find("pod domain") != std::string::npos);
    CHECK_EQ(w.dev.count(), base);
    // The pod is missing (a pod that predates resource domains).
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, std::string(64, 'e'), pod_id), req(5000, 10000), &d, &msg), ESTALE);
    CHECK(msg.find("predates resource domains") != std::string::npos);
    CHECK_EQ(w.dev.count(), base);
    // A kernel that cannot apply bandwidth retires the domain it just made.
    w.dev.ule = false;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(5000, 10000), &d, &msg), EOPNOTSUPP);
    CHECK(msg.find("ULE") != std::string::npos);
    CHECK_EQ(w.dev.count(), base);
    w.dev.ule = true;
    // Table full and per-uid limits name their sysctl.
    w.dev.max_per_uid = w.dev.uid_made();
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(5000, 10000), &d, &msg), EDQUOT);
    CHECK(msg.find("kern.rdom.max_per_uid") != std::string::npos);
    w.dev.max_per_uid = 1024;
    w.dev.max_entries = w.dev.count();
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(5000, 10000), &d, &msg), ENOSPC);
    CHECK(msg.find("kern.rdom.max") != std::string::npos);
    w.dev.max_entries = 16384;
    // Not root: the root descriptor is refused, nothing is attempted.
    fake_device unprivileged;
    unprivileged.privileged = false;
    client uc(unprivileged);
    handle uroot;
    CHECK_EQ(uc.open_root(&uroot), EPERM);
    CHECK_EQ(unprivileged.count(), 0u);
}

static json ready_record(const std::string& path, uint64_t id) {
    json r = make_intent_record({0x1122334455667788ULL, 0x99aabbccddeeff00ULL}, path);
    make_record_ready(r, id);
    return r;
}

static void test_update() {
    world w;
    const uint64_t pod_id = w.make_pod();
    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(50000, 100000), &d, &msg), 0);
    json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
    rec["quota_us"] = 50000;
    rec["period_us"] = 100000;
    auto* dom = w.dev.find("5bsd-cri/" + POD + "/" + CTR);

    // Quota alone keeps the live period.
    CHECK_EQ(update_cpu(w.c, rec, req(20000, 0), &msg), 0);
    CHECK_EQ(dom->cpu_quota, uint64_t{20000000});
    CHECK_EQ(dom->cpu_period, uint64_t{100000000});
    CHECK_EQ(rec["quota_us"].get<int64_t>(), 20000);
    // Period alone keeps the live quota.
    cpu_request p;
    p.period_us = 50000;
    CHECK_EQ(update_cpu(w.c, rec, p, &msg), 0);
    CHECK_EQ(dom->cpu_quota, uint64_t{20000000});
    CHECK_EQ(dom->cpu_period, uint64_t{50000000});
    CHECK_EQ(rec["period_us"].get<uint64_t>(), uint64_t{50000});
    // Empty is no change and no kernel call.
    CHECK_EQ(update_cpu(w.c, rec, cpu_request{}, &msg), 0);
    CHECK_EQ(dom->cpu_quota, uint64_t{20000000});
    // Clear: the kernel forgets the period, the record remembers it.
    CHECK_EQ(update_cpu(w.c, rec, req(-1, 0), &msg), 0);
    CHECK(!dom->cpu_has);
    CHECK_EQ(dom->cpu_period, uint64_t{0});
    CHECK_EQ(rec["quota_us"].get<int64_t>(), -1);
    CHECK_EQ(rec["period_us"].get<uint64_t>(), uint64_t{50000});
    // Back to finite without a period: the remembered one.
    CHECK_EQ(update_cpu(w.c, rec, req(10000, 0), &msg), 0);
    CHECK_EQ(dom->cpu_quota, uint64_t{10000000});
    CHECK_EQ(dom->cpu_period, uint64_t{50000000});
    // A period given with the unlimited clear is remembered, nothing applied.
    CHECK_EQ(update_cpu(w.c, rec, req(-1, 20000), &msg), 0);
    CHECK(!dom->cpu_has);
    CHECK_EQ(rec["period_us"].get<uint64_t>(), uint64_t{20000});
    // The same pair again is a no-op.
    CHECK_EQ(update_cpu(w.c, rec, req(-1, 20000), &msg), 0);
    // An invalid value fails with the record and the kernel unchanged.
    CHECK_EQ(update_cpu(w.c, rec, req(10000, 0), &msg), 0);
    json before = rec;
    CHECK_EQ(update_cpu(w.c, rec, req(900, 0), &msg), EINVAL);
    CHECK_EQ(update_cpu(w.c, rec, req(5000, 999), &msg), EINVAL);
    CHECK(rec == before);
    CHECK_EQ(dom->cpu_quota, uint64_t{10000000});
    CHECK_EQ(dom->cpu_period, uint64_t{20000000});
}

namespace {
// A device that misreports the quota after a policy call: someone else
// changing the domain, or a kernel that clamps.  update_cpu must notice, put
// the previous values back, and report both.
class tamper_device final : public device {
   public:
    explicit tamper_device(device& inner) : inner_(inner) {}
    bool tamper{false};
    bool restore_fails{false};
    int policy_calls{0};
    int ioctl(unsigned long cmd, void* request) override {
        if (cmd == RDOM_POLICY) {
            policy_calls++;
            if (restore_fails && policy_calls > 1) return EBUSY;
        }
        int e = inner_.ioctl(cmd, request);
        if (e == 0 && tamper && cmd == RDOM_INFO && policy_calls > 0 &&
            static_cast<rdom_info*>(request)->state.cpu_quota != RDOM_CPU_UNLIMITED &&
            policy_calls == 1)
            static_cast<rdom_info*>(request)->state.cpu_quota += 1000000;
        return e;
    }
    int close(int fd) override { return inner_.close(fd); }

   private:
    device& inner_;
};
}  // namespace

static void test_update_verifies_the_readback() {
    fake_device kernel;
    tamper_device dev(kernel);
    client c(dev);
    handle root;
    CHECK_EQ(c.open_root(&root), 0);
    created_domain pod, d;
    std::string msg;
    CHECK_EQ(create_domain(c, root, make_target(POD, "", 0), {}, &pod, &msg), 0);
    CHECK_EQ(create_domain(c, root, make_target(CTR, POD, pod.id), req(50000, 100000), &d, &msg), 0);
    json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
    rec["quota_us"] = 50000;
    rec["period_us"] = 100000;
    dev.policy_calls = 0;
    dev.tamper = true;
    CHECK_EQ(update_cpu(c, rec, req(20000, 0), &msg), EIO);
    CHECK(msg.find("did not read back") != std::string::npos);
    CHECK(msg.find("previous values restored") != std::string::npos);
    CHECK_EQ(rec["quota_us"].get<int64_t>(), 50000);  // record unchanged
    auto* dom = kernel.find("5bsd-cri/" + POD + "/" + CTR);
    CHECK_EQ(dom->cpu_quota, uint64_t{50000000});     // the restore
    // The restore fails too: said, not hidden.
    dev.policy_calls = 0;
    dev.restore_fails = true;
    CHECK_EQ(update_cpu(c, rec, req(30000, 0), &msg), EIO);
    CHECK(msg.find("restoring the previous values failed") != std::string::npos);
}

static void test_update_on_a_gone_domain() {
    world w;
    const uint64_t pod_id = w.make_pod();
    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(50000, 100000), &d, &msg), 0);
    json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
    CHECK_EQ(retire_record_domain(w.c, rec, &msg), 0);
    // Retired: the key no longer names that identity.
    CHECK_EQ(update_cpu(w.c, rec, req(20000, 0), &msg), ESTALE);
    // A key reused by a different domain is refused by identity.
    created_domain again;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(40000, 100000), &again, &msg), 0);
    CHECK(again.id != d.id);
    CHECK_EQ(update_cpu(w.c, rec, req(20000, 0), &msg), ESTALE);
    CHECK_EQ(w.dev.find("5bsd-cri/" + POD + "/" + CTR)->cpu_quota, uint64_t{40000000});
    // A record with no domain path.
    json bad = json::object();
    CHECK_EQ(update_cpu(w.c, bad, req(20000, 0), &msg), EINVAL);
}

static void test_retire() {
    world w;
    const uint64_t pod_id = w.make_pod();
    const unsigned base = w.dev.count();
    created_domain d;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(50000, 100000), &d, &msg), 0);
    json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
    d.domain.reset();
    CHECK_EQ(w.dev.count(), base + 1);
    CHECK_EQ(retire_record_domain(w.c, rec, &msg), 0);
    CHECK_EQ(w.dev.count(), base);
    // Retiring it again, or one that never existed, is success.
    CHECK_EQ(retire_record_domain(w.c, rec, &msg), 0);
    // A retire by an old identity does not retire the new domain of the key.
    created_domain again;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(40000, 100000), &again, &msg), 0);
    again.domain.reset();
    CHECK_EQ(retire_record_domain(w.c, rec, &msg), 0);
    CHECK(w.dev.find("5bsd-cri/" + POD + "/" + CTR) != nullptr);
    // An intent record (the crash orphan) retires by key.
    json intent = make_intent_record({0x1122334455667788ULL, 0x99aabbccddeeff00ULL},
                                     "5bsd-cri/" + POD + "/" + CTR);
    CHECK_EQ(retire_record_domain(w.c, intent, &msg), 0);
    CHECK(w.dev.find("5bsd-cri/" + POD + "/" + CTR) == nullptr);
    // The pod domain goes with its infra container.
    json pod_rec = ready_record("5bsd-cri/" + POD, pod_id);
    CHECK_EQ(retire_record_domain(w.c, pod_rec, &msg), 0);
    CHECK_EQ(w.dev.count(), base - 1);
}

// ---- E5-2: pod-level quota (nested) -----------------------------------------

static const resource_caps NESTED{true, true};
static const uint64_t kBoth = RDOM_CAP_CPU_BANDWIDTH | kCapCpuNested;

static std::string ctr_name(char c) { return std::string(64, c); }

// The pod domain of the infra container carries the pod quota (the infra's own
// create applies it); containers under it carry theirs.  With nesting the
// effective quota of a container is the least on its chain: an inner quota
// ABOVE the outer one is accepted and does not raise the limit.
static void test_pod_quota_nests_with_the_capability() {
    world w;
    w.dev.features = kBoth;
    created_domain pod;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(POD, "", 0), req(100000, 100000), &pod, &msg, NESTED), 0);
    auto* pd = w.dev.find("5bsd-cri/" + POD);
    CHECK(pd != nullptr && pd->cpu_has);
    CHECK_EQ(pd->cpu_quota, uint64_t{100000} * 1000);

    created_domain c1, c2;
    // Below the pod quota, and ABOVE it (the pod still binds).
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod.id), req(50000, 100000), &c1, &msg, NESTED), 0);
    CHECK_EQ(create_domain(w.c, w.root, make_target(ctr_name('c'), POD, pod.id), req(300000, 100000), &c2, &msg, NESTED), 0);
    CHECK_EQ(w.dev.find("5bsd-cri/" + POD + "/" + CTR)->cpu_quota, uint64_t{50000} * 1000);
    CHECK_EQ(w.dev.find("5bsd-cri/" + POD + "/" + ctr_name('c'))->cpu_quota, uint64_t{300000} * 1000);
    CHECK_EQ(pd->cpu_quota, uint64_t{100000} * 1000);
    // A container with no quota under a limited pod needs no nesting at all.
    created_domain c3;
    CHECK_EQ(create_domain(w.c, w.root, make_target(ctr_name('d'), POD, pod.id), cpu_request{}, &c3, &msg, NESTED), 0);
    CHECK(!w.dev.find("5bsd-cri/" + POD + "/" + ctr_name('d'))->cpu_has);
}

// Without RDOM_CAP_CPU_NESTED a quota below a limited pod is refused BEFORE any
// kernel policy call, with the reason in the message, and leaves no domain.
static void test_container_quota_under_a_pod_quota_refused_without_nesting() {
    world w;  // fake kernel: bandwidth only
    created_domain pod;
    std::string msg;
    CHECK_EQ(create_domain(w.c, w.root, make_target(POD, "", 0), req(100000, 100000), &pod, &msg), 0);
    const unsigned base = w.dev.count();
    const unsigned calls = w.dev.policy_calls;
    created_domain c1;
    const int e = create_domain(w.c, w.root, make_target(CTR, POD, pod.id), req(50000, 100000), &c1, &msg);
    CHECK_EQ(e, EBUSY);
    CHECK(msg.find("RDOM_CAP_CPU_NESTED") != std::string::npos);
    CHECK(msg.find("pod") != std::string::npos);
    CHECK_EQ(w.dev.policy_calls, calls);  // refused before the kernel was asked
    CHECK_EQ(w.dev.count(), base);        // and no domain was left
    CHECK(w.dev.find("5bsd-cri/" + POD + "/" + CTR) == nullptr);
    // The same with the kernel's own refusal (a runtime that believes in nesting
    // on a kernel that has none): EBUSY, the message names the missing bit.
    created_domain c2;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod.id), req(50000, 100000), &c2, &msg, NESTED), EBUSY);
    CHECK(msg.find("RDOM_CAP_CPU_NESTED") != std::string::npos);
    CHECK_EQ(w.dev.count(), base);
    // A container with no quota is still fine.
    created_domain c3;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod.id), cpu_request{}, &c3, &msg), 0);
}

// Updating the POD quota while its containers are limited: raise, lower below
// a container's quota, clear (the outer cleared: the containers keep theirs).
static void test_update_the_pod_quota_under_limited_containers() {
    world w;
    w.dev.features = kBoth;
    std::string msg;
    created_domain pod, c1;
    CHECK_EQ(create_domain(w.c, w.root, make_target(POD, "", 0), req(100000, 100000), &pod, &msg, NESTED), 0);
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod.id), req(80000, 100000), &c1, &msg, NESTED), 0);
    json prec = ready_record("5bsd-cri/" + POD, pod.id);
    prec["quota_us"] = 100000;
    prec["period_us"] = 100000;
    auto* pd = w.dev.find("5bsd-cri/" + POD);
    auto* cd = w.dev.find("5bsd-cri/" + POD + "/" + CTR);

    CHECK_EQ(update_cpu(w.c, prec, req(200000, 0), &msg), 0);
    CHECK_EQ(pd->cpu_quota, uint64_t{200000} * 1000);
    CHECK_EQ(jint(prec["quota_us"]), int64_t{200000});
    // Below the container's own quota: the pod binds from now on, no error.
    CHECK_EQ(update_cpu(w.c, prec, req(20000, 0), &msg), 0);
    CHECK_EQ(pd->cpu_quota, uint64_t{20000} * 1000);
    CHECK_EQ(cd->cpu_quota, uint64_t{80000} * 1000);
    // Outer cleared: the container's quota stays, the pod is unlimited again.
    CHECK_EQ(update_cpu(w.c, prec, req(-1, 0), &msg), 0);
    CHECK(!pd->cpu_has);
    CHECK_EQ(pd->cpu_period, uint64_t{0});
    CHECK(cd->cpu_has);
    CHECK_EQ(cd->cpu_quota, uint64_t{80000} * 1000);
    CHECK_EQ(jint(prec["quota_us"]), int64_t{-1});
    // And back on with the remembered period.
    CHECK_EQ(update_cpu(w.c, prec, req(50000, 0), &msg), 0);
    CHECK_EQ(pd->cpu_period, uint64_t{100000} * 1000);
    // The inner quota can be cleared and set again under a limited pod.
    json crec = ready_record("5bsd-cri/" + POD + "/" + CTR, c1.id);
    crec["quota_us"] = 80000;
    crec["period_us"] = 100000;
    CHECK_EQ(update_cpu(w.c, crec, req(-1, 0), &msg), 0);
    CHECK(!cd->cpu_has);
    CHECK_EQ(update_cpu(w.c, crec, req(400000, 0), &msg), 0);  // above the pod's
    CHECK_EQ(cd->cpu_quota, uint64_t{400000} * 1000);
}

// A kernel without nesting refuses the pod quota while a container is limited,
// and a failed update leaves the kernel and the record as they were.
static void test_update_the_pod_quota_refused_without_nesting() {
    world w;  // bandwidth only
    std::string msg;
    const uint64_t pod_id = w.make_pod();
    created_domain c1;
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(80000, 100000), &c1, &msg), 0);
    json prec = ready_record("5bsd-cri/" + POD, pod_id);
    const json before = prec;
    auto* pd = w.dev.find("5bsd-cri/" + POD);
    CHECK_EQ(update_cpu(w.c, prec, req(100000, 100000), &msg), EBUSY);
    CHECK(msg.find("RDOM_CAP_CPU_NESTED") != std::string::npos);
    CHECK(!pd->cpu_has);
    CHECK(prec == before);
    // The same with the runtime believing in nesting.
    CHECK_EQ(update_cpu(w.c, prec, req(100000, 100000), &msg), EBUSY);
    CHECK(msg.find("RDOM_CAP_CPU_NESTED") != std::string::npos);
    CHECK(!pd->cpu_has);
    CHECK(prec == before);
}

// RDOM_CPU_NEST_MAX = 4: limited domains on one chain.  The fifth is EBUSY and
// the message says so; nothing changes.
static void test_nesting_depth_limit() {
    world w;
    w.dev.features = kBoth;
    std::string msg;
    // 5bsd-cri/a/b/c/d/e, as a runtime that nested deeper than the layout does.
    handle h[6];
    const char* keys[] = {"5bsd-cri", "a", "b", "c", "d", "e"};
    CHECK_EQ(w.c.open_key(w.root, keys[0], true, 0, &h[0]), 0);
    uint64_t ids[6] = {};
    for (int i = 1; i < 6; i++) CHECK_EQ(w.c.open_key(h[i - 1], keys[i], true, 0, &h[i], &ids[i]), 0);
    // Limit b, c, d, e (levels 3..6 of the path): four limited levels.
    for (int i = 5; i >= 2; i--) CHECK_EQ(w.c.set_cpu(h[i], 50000000, 100000000), 0);
    // A fifth (a) is refused by the kernel ...
    CHECK_EQ(w.c.set_cpu(h[1], 50000000, 100000000), EBUSY);
    // ... and through update_cpu, with the bound named, and nothing changes.
    json rec = ready_record("5bsd-cri/a", ids[1]);
    const json before = rec;
    CHECK_EQ(update_cpu(w.c, rec, req(50000, 100000), &msg), EBUSY);
    CHECK(msg.find("RDOM_CPU_NEST_MAX") != std::string::npos);
    CHECK(msg.find("4") != std::string::npos);
    CHECK(rec == before);
    CHECK(!w.dev.find("5bsd-cri/a")->cpu_has);
    // Freeing one level lets it in: the bound is per chain, not global.
    CHECK_EQ(w.c.clear_cpu(h[2]), 0);
    CHECK_EQ(update_cpu(w.c, rec, req(50000, 100000), &msg), 0);
}

// E5-2: a jail attach (start, exec) fails with EPERM when the attaching
// process has a realtime or idle class and the chain it joins has a quota at ANY
// level: a container with no quota of its own under a limited pod included.
static void test_chain_has_quota_sees_the_pod_level() {
    world w;
    w.dev.features = kBoth;
    std::string msg;
    created_domain pod, c1;
    CHECK_EQ(create_domain(w.c, w.root, make_target(POD, "", 0), cpu_request{}, &pod, &msg, NESTED), 0);
    CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod.id), cpu_request{}, &c1, &msg, NESTED), 0);
    json crec = ready_record("5bsd-cri/" + POD + "/" + CTR, c1.id);
    CHECK(!chain_has_quota(w.c, crec));  // nothing limited
    handle h;
    CHECK_EQ(w.c.open_key(w.root, runtime_root_key, false, 0, &h), 0);
    handle ph;
    CHECK_EQ(w.c.open_key(h, POD, false, 0, &ph), 0);
    CHECK_EQ(w.c.set_cpu(ph, 100000000, 100000000), 0);
    CHECK(!record_has_quota(json{{"rdom", crec}}));   // the container's own record says nothing
    CHECK(chain_has_quota(w.c, crec));                // the chain does: the pod's
    CHECK_EQ(w.c.clear_cpu(ph), 0);
    CHECK(!chain_has_quota(w.c, crec));
    // A record whose domain is gone is not limited (and not an error).
    json gone = ready_record("5bsd-cri/" + POD + "/" + std::string(64, 'z'), 99999);
    CHECK(!chain_has_quota(w.c, gone));
    CHECK(!chain_has_quota(w.c, json::object()));
}

// The exact resources CRI-O writes into the OCI spec (design 2.3, review M4).  The
// strings are what internal/factory/container's SpecSetLinuxContainerResources
// produces for the kubelet's requests: shares are always 2, a CRI quota of 0 becomes
// -1 on FreeBSD, the period is the CFS period.  They are COPIED BY HAND from the CRI-O
// test TestFreeBSDOCICPUSection (patch-internal_factory_container_oci_cpu_json_test.go),
// which pins the same three strings against the generator; nothing links the two
// copies mechanically, so a change to either must change both.
static const char* const kUnlimited = R"({"shares":2,"quota":-1,"period":100000})";
static const char* const kLimited = R"({"shares":2,"quota":20000,"period":100000})";
static const char* const kInfra = R"({"shares":2,"quota":-1,"period":100000})";

static void test_the_oci_cpu_sections_crio_generates() {
    for (const char* text : {kUnlimited, kInfra}) {
        auto r = parse_create_resources(cfg(json::parse(text)), ON);
        CHECK(r.cpu.quota_us && *r.cpu.quota_us == -1);
        CHECK(r.cpu.period_us && *r.cpu.period_us == 100000);
        // The same section parses without the capability (pre-E5-1 kernels).
        CHECK_EQ(error_of([&] { parse_create_resources(cfg(json::parse(text)), OFF); }), std::string());
    }
    auto l = parse_create_resources(cfg(json::parse(kLimited)), ON);
    CHECK(l.cpu.quota_us && *l.cpu.quota_us == 20000);
    CHECK(l.cpu.period_us && *l.cpu.period_us == 100000);
    // Not emitted by CRI-O (it maps a CRI quota of 0 to -1): refused, not guessed.
    CHECK(!error_of([] {
               parse_create_resources(cfg(json::parse(R"({"shares":2,"quota":0,"period":100000})")), ON);
           }).empty());
    // The generator writes "shares":0 when the CRI request carried none; neutral.
    CHECK_EQ(error_of([] {
                 parse_create_resources(cfg(json::parse(R"({"shares":0,"quota":-1,"period":100000})")), ON);
             }),
             std::string());
}

// M2 (review 1): the placement-failure rollback restores from the kernel's values
// read before the change, not from a record that may have no quota.
static void test_restore_uses_the_live_values() {
    for (int shape = 0; shape < 3; shape++) {
        world w;
        const uint64_t pod_id = w.make_pod();
        created_domain d;
        std::string msg;
        // shape 0: created without a quota (record has no quota_us or period_us);
        // shape 1: created with a quota and a record; shape 2: record with a period only.
        cpu_request created;
        if (shape == 1) created = req(50000, 100000);
        CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), created, &d, &msg), 0);
        json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
        if (shape == 1) {
            rec["quota_us"] = 50000;
            rec["period_us"] = 100000;
        } else if (shape == 2) {
            rec["period_us"] = 100000;
        }
        const json before = rec;
        auto* dom = w.dev.find("5bsd-cri/" + POD + "/" + CTR);
        const uint64_t q0 = dom->cpu_has ? dom->cpu_quota : RDOM_CPU_UNLIMITED;
        const uint64_t p0 = dom->cpu_has ? dom->cpu_period : 0;
        cpu_snapshot snap;
        CHECK_EQ(update_cpu(w.c, rec, req(200000, 100000), &msg, nullptr, &snap), 0);
        CHECK(snap.valid);
        CHECK_EQ(dom->cpu_quota, uint64_t{200000000});
        // Placement failed: restore.
        CHECK_EQ(restore_cpu(w.c, rec, before, snap, &msg), 0);
        CHECK_EQ(dom->cpu_has ? dom->cpu_quota : RDOM_CPU_UNLIMITED, q0);
        CHECK_EQ(dom->cpu_has ? dom->cpu_period : 0, p0);
        CHECK(rec == before);
    }
    // A snapshot that was never taken restores nothing and says so.
    world w;
    json rec = json::object();
    std::string msg;
    CHECK_EQ(restore_cpu(w.c, rec, rec, cpu_snapshot{}, &msg), EINVAL);
}

// L4 (review 1): a record from another boot is "already gone".
static void test_a_record_from_another_boot_is_gone() {
    // Each half of the boot identity alone is enough to make it another boot.
    for (int which = 0; which < 2; which++) {
        world w;
        const uint64_t pod_id = w.make_pod();
        created_domain d;
        std::string msg;
        CHECK_EQ(create_domain(w.c, w.root, make_target(CTR, POD, pod_id), req(50000, 100000), &d, &msg), 0);
        json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
        rec["boot"][which] = uint64_t{12345};
        CHECK_EQ(retire_record_domain(w.c, rec, &msg), 0);
        CHECK(w.dev.find("5bsd-cri/" + POD + "/" + CTR) != nullptr);  // the live domain is untouched
        CHECK_EQ(update_cpu(w.c, rec, req(20000, 0), &msg), ESTALE);
        CHECK_EQ(w.dev.find("5bsd-cri/" + POD + "/" + CTR)->cpu_quota, uint64_t{50000000});
    }
}

namespace {
// A device whose RDOM_RETIRE fails with EINTR the first `fail` times.
class flaky_retire_device final : public device {
   public:
    explicit flaky_retire_device(device& inner) : inner_(inner) {}
    int fail{0};
    int ioctl(unsigned long cmd, void* request) override {
        if (cmd == RDOM_RETIRE && fail > 0) {
            fail--;
            return EINTR;
        }
        return inner_.ioctl(cmd, request);
    }
    int close(int fd) override { return inner_.close(fd); }

   private:
    device& inner_;
};
}  // namespace

// Review 2 M2: a failed retire on delete is counted and answered "retry" so the
// caller keeps the state; after the bound it is "gave_up"; success is "done".
static void test_retire_for_delete() {
    fake_device kernel;
    flaky_retire_device dev(kernel);
    client c(dev);
    handle root;
    CHECK_EQ(c.open_root(&root), 0);
    created_domain pod, d;
    std::string msg;
    CHECK_EQ(create_domain(c, root, make_target(POD, "", 0), {}, &pod, &msg), 0);
    CHECK_EQ(create_domain(c, root, make_target(CTR, POD, pod.id), req(50000, 100000), &d, &msg), 0);
    d.domain.reset();
    json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
    const unsigned live = kernel.count();
    // Fails twice, then succeeds: retry, retry, done; the domain survives until then.
    dev.fail = 2;
    CHECK(retire_for_delete(c, rec, &msg) == retire_result::retry);
    CHECK_EQ(rec["retire_attempts"].get<int>(), 1);
    CHECK_EQ(kernel.count(), live);
    CHECK(retire_for_delete(c, rec, &msg) == retire_result::retry);
    CHECK_EQ(rec["retire_attempts"].get<int>(), 2);
    CHECK(retire_for_delete(c, rec, &msg) == retire_result::done);
    CHECK_EQ(kernel.count(), live - 1);
    // Done again for a domain that is gone.
    CHECK(retire_for_delete(c, rec, &msg) == retire_result::done);
    // A retire that keeps failing is bounded: the fifth failure gives up.
    created_domain d2;
    CHECK_EQ(create_domain(c, root, make_target(std::string(64, 'q'), POD, pod.id), req(50000, 100000), &d2, &msg), 0);
    d2.domain.reset();
    json rec2 = ready_record("5bsd-cri/" + POD + "/" + std::string(64, 'q'), d2.id);
    dev.fail = 100;
    for (int i = 1; i < 5; i++) CHECK(retire_for_delete(c, rec2, &msg) == retire_result::retry);
    CHECK(retire_for_delete(c, rec2, &msg) == retire_result::gave_up);
    CHECK_EQ(rec2["retire_attempts"].get<int>(), 5);
    CHECK(msg.size() > 0);
}

// Review 2 R-M1: a jail found by name is removed only when it is bound to this record's domain.
static void test_jail_belongs_to_record() {
    fake_device dev;
    client c(dev);
    handle root;
    CHECK_EQ(c.open_root(&root), 0);
    created_domain pod, d, other;
    std::string msg, why;
    CHECK_EQ(create_domain(c, root, make_target(POD, "", 0), {}, &pod, &msg), 0);
    CHECK_EQ(create_domain(c, root, make_target(CTR, POD, pod.id), req(50000, 100000), &d, &msg), 0);
    CHECK_EQ(create_domain(c, root, make_target(std::string(64, 'o'), POD, pod.id), req(50000, 100000), &other, &msg), 0);
    d.domain.reset();
    json rec = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
    CHECK(jail_belongs_to_record(c, rec, d.id, &why));
    // A foreign jail: another domain's id, the pod's, none at all.
    CHECK(!jail_belongs_to_record(c, rec, other.id, &why));
    CHECK(why.size() > 0);
    CHECK(!jail_belongs_to_record(c, rec, pod.id, &why));
    CHECK(!jail_belongs_to_record(c, rec, std::nullopt, &why));
    // The domain is gone: nothing proves the jail is ours.
    json gone = ready_record("5bsd-cri/" + POD + "/" + CTR, d.id);
    CHECK_EQ(retire_record_domain(c, gone, &msg), 0);
    CHECK(!jail_belongs_to_record(c, rec, d.id, &why));
}

// Review 2 R-M2: a device that could not be used counts like a failed retire.
static void test_note_retire_failure_is_bounded() {
    json rec = json::object();
    for (int i = 1; i < 5; i++) CHECK(note_retire_failure(rec) == retire_result::retry);
    CHECK(note_retire_failure(rec) == retire_result::gave_up);
    CHECK_EQ(rec["retire_attempts"].get<int>(), 5);
}

static void test_features_list_quota_and_memory_with_their_bits() {
    runtime_features f = features_for_kernel(RDOM_CAP_CPU_BANDWIDTH);
    bool ok = false;
    CHECK_EQ(f.enforce, (std::vector<std::string>{"cpu.quota"}));
    check_lines(f, &ok);
    CHECK(ok);

    f = features_for_kernel(RDOM_CAP_MEMORY);
    CHECK_EQ(f.enforce, (std::vector<std::string>{"memory.limit"}));
    check_lines(f, &ok);
    CHECK(ok);
    CHECK_EQ(needed_bits({"memory.limit"}), uint64_t{RDOM_CAP_MEMORY});

    f.enforce = {"memory.limit"};
    f.kernel_features = uint64_t{0};
    check_lines(f, &ok);
    CHECK(!ok);
}

int main() {
    test_create_parser_without_the_capability();
    test_create_parser_with_the_capability();
    test_the_other_gates_stay();
    test_update_parser();
    test_capability_from_the_kernel_bits();
    test_memory_parser_is_feature_gated();
    test_nested_capability_needs_both_bits();
    test_features_list_nested_only_with_both_bits();
    test_key_fits();
    test_retire_for_delete();
    test_jail_belongs_to_record();
    test_note_retire_failure_is_bounded();
    test_the_oci_cpu_sections_crio_generates();
    test_restore_uses_the_live_values();
    test_a_record_from_another_boot_is_gone();
    test_target();
    test_create_infra_and_container();
    test_create_memory_is_applied_or_fails_closed();
    test_memory_update_verifies_and_restores();
    test_memory_busy_names_the_swap_rule();
    test_rollback_restores_each_knob_independently();
    test_create_clamps_and_says_so();
    test_create_failures_leave_nothing();
    test_update();
    test_update_verifies_the_readback();
    test_update_on_a_gone_domain();
    test_retire();
    test_features_list_quota_and_memory_with_their_bits();
    test_pod_quota_nests_with_the_capability();
    test_container_quota_under_a_pod_quota_refused_without_nesting();
    test_update_the_pod_quota_under_limited_containers();
    test_update_the_pod_quota_refused_without_nesting();
    test_nesting_depth_limit();
    test_chain_has_quota_sees_the_pod_level();
    return finish("rdom apply");
}
