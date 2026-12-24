// Unit tests of the runtime rules: the state record, stop_requested, the
// readback JSON, the OOM evidence, the final readback at the first stopped
// `state`, and the sweep rule (including create-in-progress and a creator
// killed at the fault point), against the in-process fake device and real
// flock(2) on real state directories.
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <unistd.h>

#include <fstream>

#include "ocijail/rdom_runtime.h"
#include "rdom_check.h"
#include "fake_rdom.h"

namespace fs = std::filesystem;
using namespace ocijail::rdom;

static const std::string POD(64, 'a');
static const std::string CTR(64, 'b');
static const std::string CTR2(64, 'c');

static void write_text(const fs::path& p, const std::string& s) {
    fs::create_directories(p.parent_path());
    std::ofstream(p) << s;
}

static json state_with_jail(int jid = 12) {
    return json{{"status", "running"}, {"jid", jid}, {"pid", 99}};
}

// A state directory as `runtime_state::create()` leaves it: a lock file and,
// once saved, state.json.
static void make_state(const fs::path& db, const std::string& id,
                       const json* st) {
    fs::create_directories(db / id);
    write_text(db / id / "state.lock", "");
    if (st != nullptr) write_text(db / id / "state.json", st->dump());
}

static void make_init_lock(const fs::path& db) {
    fs::create_directories(db);
    write_text(db / ".ocijail-state.lock", "");
}

static void test_cpu_ranges() {
    CHECK_EQ(format_cpu_ranges({}), std::string(""));
    CHECK_EQ(format_cpu_ranges({0}), std::string("0"));
    CHECK_EQ(format_cpu_ranges({0, 1, 2, 3}), std::string("0-3"));
    CHECK_EQ(format_cpu_ranges({0, 1}), std::string("0-1"));
    CHECK_EQ(format_cpu_ranges({0, 2, 3, 4, 9}), std::string("0,2-4,9"));
}

static void test_features() {
    runtime_features f;
    f.kernel_features = 1;
    json j = features_json(f);
    CHECK_EQ(j["version"].get<int>(), 1);
    CHECK(j["enforce"].is_array() && j["enforce"].empty());  // enables nothing
    CHECK(j["ignored"][0] == "process.oomScoreAdj");
    CHECK_EQ(j["kernel_features"].get<uint64_t>(), uint64_t{1});
    CHECK_EQ(j["readback_version"].get<int>(), readback_version);
    f.kernel_features.reset();
    CHECK(features_json(f)["kernel_features"].is_null());
    // The check: nothing enforced always passes, even with no rdom at all.
    bool ok = false;
    auto lines = check_lines(f, &ok);
    CHECK(ok);
    CHECK_EQ(lines.back(), std::string("ok=1"));
    CHECK_EQ(lines[0], std::string("kernel_features=none"));
    CHECK_EQ(lines[2], std::string("enforce=none"));
    // A control that needs a bit the kernel lacks fails the check.
    f.enforce = {"cpu.quota"};
    f.kernel_features = 0;
    check_lines(f, &ok);
    CHECK(!ok);
    f.kernel_features = RDOM_CAP_CPU_BANDWIDTH;
    check_lines(f, &ok);
    CHECK(ok);
    f.enforce = {"cpu.quota", "memory.limit"};
    check_lines(f, &ok);
    CHECK(!ok);  // memory needs E4a's bit
    f.kernel_features = RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_MEMORY;
    check_lines(f, &ok);
    CHECK(ok);
    // An unknown control can never pass.
    f.enforce = {"pids.max"};
    check_lines(f, &ok);
    CHECK(!ok);
    CHECK_EQ(needed_bits({}), uint64_t{0});
    CHECK_EQ(needed_bits({"cpu.quota"}), uint64_t{RDOM_CAP_CPU_BANDWIDTH});
}

// ---- records and stop ----

static void test_record_and_stop() {
    json st = json::object();
    CHECK(!has_record(st));
    CHECK(!state_has_jail(st));
    CHECK(!stop_requested(st));
    const boot_id boot{1, 2};
    st["rdom"] = make_intent_record(boot, "5bsd-cri/p/c");
    CHECK(has_record(st));
    CHECK(record_is_intent(st));
    CHECK_EQ(st["rdom"]["key_path"].get<std::string>(), std::string("5bsd-cri/p/c"));
    CHECK(!state_has_jail(st));  // an intent record never has a jail
    make_record_ready(st["rdom"], 42);
    CHECK(!record_is_intent(st));
    CHECK_EQ(st["rdom"]["id"].get<uint64_t>(), uint64_t{42});
    st["jid"] = 7;
    CHECK(state_has_jail(st));
    st["jid"] = 0;
    CHECK(!state_has_jail(st));

    // stop_requested: the first request is kept.
    CHECK(record_stop(st, 15, 1000));
    CHECK(stop_requested(st));
    CHECK(!record_stop(st, 9, 2000));
    CHECK_EQ(st["stop_requested"]["signal"].get<int>(), 15);
    CHECK_EQ(st["stop_requested"]["time"].get<int64_t>(), int64_t{1000});

    // Review 4 F3: only a delivered, non-zero signal to a running container.
    json a = json::object();
    CHECK(!record_stop_if_delivered(a, 15, true, ESRCH, 1));   // not delivered
    CHECK(!record_stop_if_delivered(a, 0, true, 0, 1));        // a probe
    CHECK(!record_stop_if_delivered(a, 15, false, 0, 1));      // already stopped
    CHECK(!stop_requested(a));
    CHECK(record_stop_if_delivered(a, 9, true, 0, 5));
    CHECK_EQ(a["stop_requested"]["signal"].get<int>(), 9);
}

// ---- readback ----

static void make_chain(fake_device& dev, client& c, uint64_t* pod_id,
                       uint64_t* ctr_id) {
    handle root, rt, ph, ch;
    CHECK_EQ(c.open_root(&root), 0);
    CHECK_EQ(c.open_key(root, runtime_root_key, true, 0, &rt), 0);
    CHECK_EQ(c.open_key(rt, POD, true, 0, &ph, pod_id), 0);
    CHECK_EQ(c.open_key(ph, CTR, true, 0, &ch, ctr_id), 0);
    (void)dev;
}

// E5-2: the readback carries the POD level of the CPU quota and the effective
// quota (the least rate on the chain), so a reader sees which level binds.
static void test_readback_pod_level_cpu() {
    fake_device dev;
    dev.features = RDOM_CAP_CPU_BANDWIDTH | RDOM_CAP_CPU_NESTED;
    client c(dev);
    uint64_t pod_id, ctr_id;
    make_chain(dev, c, &pod_id, &ctr_id);
    handle root, rt, ph, ch;
    CHECK_EQ(c.open_root(&root), 0);
    CHECK_EQ(c.open_key(root, runtime_root_key, false, 0, &rt), 0);
    CHECK_EQ(c.open_key(rt, POD, false, 0, &ph), 0);
    CHECK_EQ(c.open_key(ph, CTR, false, 0, &ch), 0);
    json st = {{"status", "running"}, {"jid", 3}};
    st["rdom"] = make_intent_record(c.boot(), std::string("5bsd-cri/") + POD + "/" + CTR);
    make_record_ready(st["rdom"], ctr_id);
    chain_t chain;
    auto rb_of = [&]() {
        CHECK_EQ(read_chain(c, st["rdom"], &chain), 0);
        return build_readback("ctr", st, chain, std::nullopt, "live");
    };

    // Nothing limited: both levels listed, nothing effective.
    json rb = rb_of();
    CHECK_EQ(rb["cpu"]["chain"].size(), size_t{2});
    CHECK_EQ(jstr(rb["cpu"]["chain"][0]["key"]), CTR);
    CHECK_EQ(jstr(rb["cpu"]["chain"][1]["key"]), POD);
    CHECK_EQ(jint(rb["cpu"]["chain"][1]["quota_us"]), int64_t{-1});
    CHECK(rb["cpu"]["effective"].is_null());

    // Pod 100000/100000 (1 CPU), container 400000/100000 (4 CPUs): the pod binds
    // although the container's own quota is the larger.
    CHECK_EQ(c.set_cpu(ph, 100000000, 100000000), 0);
    CHECK_EQ(c.set_cpu(ch, 400000000, 100000000), 0);
    rb = rb_of();
    CHECK_EQ(jint(rb["cpu"]["quota_us"]), int64_t{400000});  // own, as before
    CHECK_EQ(jint(rb["cpu"]["chain"][0]["quota_us"]), int64_t{400000});
    CHECK_EQ(jint(rb["cpu"]["chain"][1]["quota_us"]), int64_t{100000});
    CHECK_EQ(jint(rb["cpu"]["chain"][1]["period_us"]), int64_t{100000});
    CHECK(rb["cpu"]["chain"][1].contains("usage_ns") && rb["cpu"]["chain"][1].contains("nr_throttled") &&
          rb["cpu"]["chain"][1].contains("throttled_ns"));
    CHECK_EQ(jstr(rb["cpu"]["effective"]["key"]), POD);
    CHECK_EQ(jint(rb["cpu"]["effective"]["quota_us"]), int64_t{100000});
    CHECK_EQ(jint(rb["cpu"]["effective"]["period_us"]), int64_t{100000});

    // The container's quota is the smaller: it binds.
    CHECK_EQ(c.set_cpu(ch, 50000000, 100000000), 0);
    rb = rb_of();
    CHECK_EQ(jstr(rb["cpu"]["effective"]["key"]), CTR);
    CHECK_EQ(jint(rb["cpu"]["effective"]["quota_us"]), int64_t{50000});

    // Different periods compare by rate: pod 50 ms per 100 ms (0.5 CPU) against
    // container 20 ms per 10 ms (2 CPUs): the pod binds.
    CHECK_EQ(c.set_cpu(ph, 50000000, 100000000), 0);
    CHECK_EQ(c.set_cpu(ch, 20000000, 10000000), 0);
    rb = rb_of();
    CHECK_EQ(jstr(rb["cpu"]["effective"]["key"]), POD);

    // Equal rates: the innermost (the container) is named.
    CHECK_EQ(c.set_cpu(ch, 50000000, 100000000), 0);
    rb = rb_of();
    CHECK_EQ(jstr(rb["cpu"]["effective"]["key"]), CTR);

    // Outer cleared: the container is the only limit.
    CHECK_EQ(c.clear_cpu(ph), 0);
    rb = rb_of();
    CHECK_EQ(jint(rb["cpu"]["chain"][1]["quota_us"]), int64_t{-1});
    CHECK_EQ(jstr(rb["cpu"]["effective"]["key"]), CTR);

    // A pod readback (only the pod entry) has the pod as its own level.
    CHECK_EQ(c.set_cpu(ph, 100000000, 100000000), 0);
    chain_t pod_chain;
    CHECK_EQ(read_pod_chain(c, POD, &pod_chain), 0);
    json prb = build_readback(POD, json::object(), pod_chain, std::nullopt, "live");
    CHECK_EQ(prb["cpu"]["chain"].size(), size_t{1});
    CHECK_EQ(jstr(prb["cpu"]["effective"]["key"]), POD);
    CHECK_EQ(jint(prb["cpu"]["quota_us"]), int64_t{100000});

    // No record, no chain: the same well-formed readback as before.
    json none = build_readback("ctr", json{{"status", "running"}}, {}, std::nullopt, "live");
    CHECK(none["cpu"]["chain"].is_array() && none["cpu"]["chain"].empty());
    CHECK(none["cpu"]["effective"].is_null());
}

static void test_readback_and_evidence() {
    fake_device dev;
    client c(dev);
    uint64_t pod_id, ctr_id;
    make_chain(dev, c, &pod_id, &ctr_id);
    json st = {{"status", "running"}, {"jid", 3}};
    st["rdom"] = make_intent_record(c.boot(), std::string("5bsd-cri/") + POD + "/" + CTR);
    make_record_ready(st["rdom"], ctr_id);
    st["rdom"]["baseline"] = {{POD, {{"failcnt", 4}}}};
    {
        handle root, rt, ph, ch;
        c.open_root(&root);
        c.open_key(root, runtime_root_key, false, 0, &rt);
        c.open_key(rt, POD, false, 0, &ph);
        c.open_key(ph, CTR, false, 0, &ch);
        CHECK_EQ(c.set_cpu(ch, 50000000, 100000000), 0);
    }
    chain_t chain;
    CHECK_EQ(read_chain(c, st["rdom"], &chain), 0);
    CHECK_EQ(chain.size(), size_t{2});  // container, then the pod; no runtime root
    CHECK_EQ(chain[0].info.key, CTR);
    CHECK_EQ(chain[1].info.key, POD);
    CHECK_EQ(*chain[0].failcnt_baseline, uint64_t{0});  // own domain is fresh
    CHECK_EQ(*chain[1].failcnt_baseline, uint64_t{4});

    json rb = build_readback("ctr", st, chain, std::string("0-3"), "live");
    CHECK_EQ(rb["version"].get<int>(), readback_version);
    CHECK_EQ(rb["source"].get<std::string>(), std::string("live"));
    CHECK(rb["domain"]["present"].get<bool>());
    CHECK_EQ(rb["cpu"]["quota_us"].get<int64_t>(), int64_t{50000});
    CHECK_EQ(rb["cpu"]["period_us"].get<int64_t>(), int64_t{100000});
    CHECK(rb["cpu"].contains("usage_ns") && rb["cpu"].contains("nr_throttled") &&
          rb["cpu"].contains("throttled_ns") && rb["cpu"].contains("clamped"));
    CHECK_EQ(rb["memory"]["limit"].get<int64_t>(), int64_t{-1});
    CHECK_EQ(rb["memory"]["chain"].size(), size_t{2});
    // E5-3 review 1 H1: the own domain's oomerr is read from the kernel's two
    // counters (mem_oomerr + mem_oomerr_foreign), on the first entry only.  Red
    // before the fix: read_chain never set it, so it read null.
    CHECK_EQ(jint(rb["memory"]["chain"][0]["oomerr"]), int64_t{0});
    CHECK_EQ(jint(rb["memory"]["chain"][0]["oomerr_baseline"]), int64_t{0});
    CHECK(rb["memory"]["chain"][1]["oomerr"].is_null());  // an ancestor's is not ours
    {
        auto* own = dev.find(std::string(runtime_root_key) + "/" + POD + "/" + CTR);
        auto* pod = dev.find(std::string(runtime_root_key) + "/" + POD);
        own->mem_oomerr = 2;
        own->mem_oomerr_foreign = 3;
        pod->mem_oomerr = 40;  // a sibling's or the pod's own processes'
        chain_t oc;
        CHECK_EQ(read_chain(c, st["rdom"], &oc), 0);
        CHECK(oc[0].oomerr && *oc[0].oomerr == 5);
        CHECK(!oc[1].oomerr);
        json orb = build_readback("ctr", st, oc, std::nullopt, "live");
        CHECK_EQ(jint(orb["memory"]["chain"][0]["oomerr"]), int64_t{5});
        CHECK_EQ(jint(orb["memory"]["chain"][0]["oomerr_own"]), int64_t{2});
        CHECK_EQ(jint(orb["memory"]["chain"][0]["oomerr_foreign"]), int64_t{3});
        CHECK_EQ(jint(orb["memory"]["chain"][1]["oomerr_own"]), int64_t{40});
        CHECK(memory_evidence(oc, oom_rule::oomerr));
        // Saturating sum: never wraps to "no evidence".
        own->mem_oomerr = UINT64_MAX;
        own->mem_oomerr_foreign = 1;
        CHECK_EQ(read_chain(c, st["rdom"], &oc), 0);
        CHECK(oc[0].oomerr && *oc[0].oomerr == UINT64_MAX);
        own->mem_oomerr = own->mem_oomerr_foreign = 0;
        pod->mem_oomerr = 0;
    }
    CHECK_EQ(rb["memory"]["chain"][1]["failcnt_baseline"].get<int>(), 4);
    CHECK_EQ(rb["cpus"].get<std::string>(), std::string("0-3"));
    CHECK(rb["stop_requested"].is_null());
    record_stop(st, 15, 77);
    rb = build_readback("ctr", st, chain, std::nullopt, "live");
    CHECK_EQ(rb["stop_requested"]["signal"].get<int>(), 15);
    CHECK(rb["cpus"].is_null());
    // A state with no record (every container today): a well-formed readback
    // that says there is no domain.
    json plain = {{"status", "running"}};
    rb = build_readback("ctr", plain, {}, std::nullopt, "live");
    CHECK(!rb["domain"]["present"].get<bool>());
    CHECK(rb["cpu"]["quota_us"].is_null());
    CHECK_EQ(rb["memory"]["chain"].size(), size_t{0});

    // A quota clear: -1, and the kernel forgot the period (0).
    {
        handle root, rt, ph, ch;
        c.open_root(&root);
        c.open_key(root, runtime_root_key, false, 0, &rt);
        c.open_key(rt, POD, false, 0, &ph);
        c.open_key(ph, CTR, false, 0, &ch);
        c.clear_cpu(ch);
    }
    read_chain(c, st["rdom"], &chain);
    rb = build_readback("ctr", st, chain, std::nullopt, "live");
    CHECK_EQ(rb["cpu"]["quota_us"].get<int64_t>(), int64_t{-1});
    CHECK_EQ(rb["cpu"]["period_us"].get<int64_t>(), int64_t{0});

    // Evidence.  Option B: a refusal at any domain on the chain since start.
    CHECK(!memory_evidence(chain, oom_rule::failcnt));
    dev.find(std::string(runtime_root_key) + "/" + POD)->mem_failcnt = 5;  // 4 -> 5
    read_chain(c, st["rdom"], &chain);
    CHECK(memory_evidence(chain, oom_rule::failcnt));
    dev.find(std::string(runtime_root_key) + "/" + POD)->mem_failcnt = 4;  // = baseline
    read_chain(c, st["rdom"], &chain);
    CHECK(!memory_evidence(chain, oom_rule::failcnt));
    dev.find(std::string(runtime_root_key) + "/" + POD + "/" + CTR)->mem_failcnt = 1;
    read_chain(c, st["rdom"], &chain);
    CHECK(memory_evidence(chain, oom_rule::failcnt));
    // An ancestor with no stored baseline is unknown, never guessed: a stale
    // failcnt of a pod that refused before this container started must not
    // read as evidence (the sibling-before-start case, baseline missing).
    {
        json no_base = st["rdom"];
        no_base.erase("baseline");
        dev.find(std::string(runtime_root_key) + "/" + POD)->mem_failcnt = 9;
        dev.find(std::string(runtime_root_key) + "/" + POD + "/" + CTR)->mem_failcnt = 0;
        chain_t cb;
        CHECK_EQ(read_chain(c, no_base, &cb), 0);
        CHECK(!memory_evidence(cb, oom_rule::failcnt));
        dev.find(std::string(runtime_root_key) + "/" + POD)->mem_failcnt = 4;
        dev.find(std::string(runtime_root_key) + "/" + POD + "/" + CTR)->mem_failcnt = 1;
    }
    // Option A: zero own-domain refusals read from the kernel are no evidence,
    // and an entry without the count (a chain made by hand) is none either.
    CHECK(!memory_evidence(chain, oom_rule::oomerr));
    {
        chain_t bare = chain;
        bare[0].oomerr.reset();
        CHECK(!memory_evidence(bare, oom_rule::oomerr));
    }
    chain[0].oomerr = 3;
    chain[0].oomerr_baseline = 3;
    CHECK(!memory_evidence(chain, oom_rule::oomerr));
    chain[0].oomerr = 4;
    CHECK(memory_evidence(chain, oom_rule::oomerr));
    // An ancestor's oomerr is never read (own domain only).
    chain[0].oomerr = 3;
    chain[1].oomerr = 99;
    chain[1].oomerr_baseline = 0;
    CHECK(!memory_evidence(chain, oom_rule::oomerr));
    CHECK(!memory_evidence({}, oom_rule::failcnt));
    CHECK(rule_of(json{{"oom_rule", "failcnt"}}) == oom_rule::failcnt);
    CHECK(rule_of(json::object()) == oom_rule::oomerr);
}

// ---- final readback ----

// E5-3 review 1 H1: option A end to end through the device.  The fake's own
// counters are raised as a refused user fault would raise the kernel's; the
// first stopped `state` must then write memory_evidence true and the oom
// marker.  Red before the fix: read_chain never set oomerr, so the evidence was
// always false and no marker was made.
static void test_finalize_option_a(const fs::path& tmp) {
    for (int foreign = 0; foreign < 2; foreign++) {
        fake_device dev;
        client c(dev);
        uint64_t pod_id, ctr_id;
        make_chain(dev, c, &pod_id, &ctr_id);
        const fs::path bundle = tmp / (foreign ? "bundle-a-foreign" : "bundle-a");
        fs::create_directories(bundle);
        json st = {{"status", "stopped"}, {"id", "ctr"}, {"jid", 3}};
        st["rdom"] = make_intent_record(c.boot(), std::string("5bsd-cri/") + POD + "/" + CTR);
        make_record_ready(st["rdom"], ctr_id);  // oom_rule absent: option A
        chain_source src = [&](const json& rec, chain_t* out) { return read_chain(c, rec, out); };
        // A sibling's (the pod domain's) SIGBUS is not this container's evidence.
        dev.find(std::string(runtime_root_key) + "/" + POD)->mem_oomerr = 7;
        json quiet = st;
        CHECK(finalize_first_stop(quiet, "ctr", bundle, src, 20));
        CHECK(!fs::exists(bundle / "oom"));
        CHECK(!quiet["rdom"]["final"]["memory_evidence"].get<bool>());
        // This container's own process took the signal.
        auto* own = dev.find(std::string(runtime_root_key) + "/" + POD + "/" + CTR);
        (foreign ? own->mem_oomerr_foreign : own->mem_oomerr) = 1;
        CHECK(finalize_first_stop(st, "ctr", bundle, src, 21));
        CHECK(fs::exists(bundle / "oom"));
        CHECK(st["rdom"]["final"]["memory_evidence"].get<bool>());
        json rb;
        std::ifstream(bundle / "rdom-final.json") >> rb;
        CHECK(rb["memory_evidence"].is_boolean() && rb["memory_evidence"].get<bool>());
        CHECK_EQ(jint(rb["memory"]["chain"][0]["oomerr"]), int64_t{1});
    }
}

static void test_finalize(const fs::path& tmp) {
    fake_device dev;
    client c(dev);
    uint64_t pod_id, ctr_id;
    make_chain(dev, c, &pod_id, &ctr_id);
    const fs::path bundle = tmp / "bundle";
    fs::create_directories(bundle);
    json st = {{"status", "stopped"}, {"id", "ctr"}, {"jid", 3}};
    st["rdom"] = make_intent_record(c.boot(), std::string("5bsd-cri/") + POD + "/" + CTR);
    make_record_ready(st["rdom"], ctr_id);
    st["rdom"]["oom_rule"] = "failcnt";
    int reads = 0;
    chain_source src = [&](const json& rec, chain_t* out) {
        reads++;
        return read_chain(c, rec, out);
    };
    // No record: nothing to do, no read.
    json plain = {{"status", "stopped"}};
    CHECK(!finalize_first_stop(plain, "ctr", bundle, src, 10));
    CHECK_EQ(reads, 0);

    // No evidence: the readback is written, no oom marker, state marked done.
    CHECK(finalize_first_stop(st, "ctr", bundle, src, 11));
    CHECK_EQ(reads, 1);
    CHECK(fs::exists(bundle / "rdom-final.json"));
    CHECK(!fs::exists(bundle / "oom"));
    CHECK(st["rdom"]["final"]["done"].get<bool>());
    // Idempotent: the second stopped `state` rereads the flag only.
    CHECK(!finalize_first_stop(st, "ctr", bundle, src, 12));
    CHECK_EQ(reads, 1);
    json rb;
    std::ifstream(bundle / "rdom-final.json") >> rb;
    CHECK_EQ(rb["source"].get<std::string>(), std::string("final"));
    CHECK(rb["live"].get<bool>());
    CHECK(!rb["memory_evidence"].get<bool>());

    // Evidence: a refusal at the pod since the start -> oom marker.
    fs::remove(bundle / "rdom-final.json");
    st["rdom"].erase("final");
    st["rdom"]["baseline"] = {{POD, {{"failcnt", 0}}}};
    dev.find(std::string(runtime_root_key) + "/" + POD)->mem_failcnt = 2;
    CHECK(finalize_first_stop(st, "ctr", bundle, src, 13));
    CHECK(fs::exists(bundle / "oom"));
    CHECK(st["rdom"]["final"]["memory_evidence"].get<bool>());
    // The marker may already exist (a retry after a failure that came later).
    st["rdom"].erase("final");
    CHECK(finalize_first_stop(st, "ctr", bundle, src, 14));

    // The domain is gone (retired, key reused or never there): no evidence,
    // the file says the domain was not live; never an error.
    fs::remove(bundle / "oom");
    st["rdom"].erase("final");
    {
        handle root, rt, ph;
        c.open_root(&root);
        c.open_key(root, runtime_root_key, false, 0, &rt);
        c.open_key(rt, POD, false, 0, &ph);
        c.retire(ph, pod_id);
    }
    CHECK(finalize_first_stop(st, "ctr", bundle, src, 15));
    CHECK(!fs::exists(bundle / "oom"));
    std::ifstream(bundle / "rdom-final.json") >> rb;
    CHECK(!rb["live"].get<bool>());

    // A failed write throws and leaves the state unfinalized: the caller logs
    // it and returns the state normally, and the next `state` retries.
    st["rdom"].erase("final");
    bool threw = false;
    try {
        finalize_first_stop(st, "ctr", tmp / "no-such-bundle", src, 16);
    } catch (const std::system_error&) {
        threw = true;
    }
    CHECK(threw);
    CHECK(!st["rdom"].contains("final"));
    // A read failure other than gone is an error too (retry later).
    chain_source bad = [](const json&, chain_t*) { return EIO; };
    threw = false;
    try {
        finalize_first_stop(st, "ctr", bundle, bad, 17);
    } catch (const std::system_error&) {
        threw = true;
    }
    CHECK(threw);
}

// ---- sweep ----

static std::string path_of(const std::string& pod) {
    return std::string(runtime_root_key) + "/" + pod;
}

static const sweep_entry* find_entry(const sweep_report& r, const std::string& p) {
    for (const auto& e : r.entries)
        if (e.key_path == p) return &e;
    return nullptr;
}

struct world {
    fake_device dev;
    client c{dev};
    handle root, rt;
    world() {
        CHECK_EQ(c.open_root(&root), 0);
        CHECK_EQ(c.open_key(root, runtime_root_key, true, 0, &rt), 0);
    }
    // Make pod (and optional containers) domains.
    void make(const std::string& pod, std::vector<std::string> ctrs = {}) {
        handle ph;
        CHECK_EQ(c.open_key(rt, pod, true, 0, &ph), 0);
        for (const auto& k : ctrs) {
            handle ch;
            CHECK_EQ(c.open_key(ph, k, true, 0, &ch), 0);
        }
    }
    fake_device::dom* dom(const std::string& rel) {
        return dev.find(std::string(runtime_root_key) + "/" + rel);
    }
    bool alive(const std::string& rel) { return dom(rel) != nullptr && !dom(rel)->retired; }
};

static void test_sweep(const fs::path& tmp) {
    const fs::path db = tmp / "db";
    make_init_lock(db);

    // No runtime root at all.
    {
        fake_device dev;
        client c(dev);
        sweep_report rep;
        CHECK_EQ(sweep(c, {db, {}, false}, &rep), 0);
        CHECK(rep.runtime_root_absent);
        CHECK(rep.entries.empty());
    }
    // (a) A pod and a container with no state at all are orphans.
    {
        world w;
        w.make(POD, {CTR});
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR)->action, std::string("retired"));
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("retired"));
        CHECK(w.dom(POD) == nullptr);  // unlinked, key free
        CHECK_EQ(w.dev.count(), 1u);   // only the runtime root remains
    }
    // (b) The keep list protects the pod, not an orphan container below it.
    {
        world w;
        w.make(POD, {CTR});
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {POD}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("kept"));
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR)->action, std::string("retired"));
        CHECK(w.alive(POD));
        CHECK(w.dom(POD + "/" + CTR) == nullptr);
    }
    // (c) A jailed state protects both (rule 3), even with all else free.
    {
        world w;
        w.make(POD, {CTR});
        json jailed = state_with_jail();
        make_state(db, POD, &jailed);
        make_state(db, CTR, &jailed);
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR)->action, std::string("skipped"));
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("skipped"));
        CHECK(w.alive(POD) && w.alive(POD + "/" + CTR));
        fs::remove_all(db / POD);
        fs::remove_all(db / CTR);
    }
    // (d) Members or jails protect (rule 4).
    {
        world w;
        w.make(POD, {CTR, CTR2});
        w.dom(POD + "/" + CTR)->members = 1;
        w.dom(POD + "/" + CTR2)->prisons = 1;
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR)->action, std::string("skipped"));
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR2)->action, std::string("skipped"));
        // F2: the pod domain is not retired over live children.
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("skipped"));
        CHECK(w.alive(POD) && w.alive(POD + "/" + CTR) && w.alive(POD + "/" + CTR2));
    }
    // (e) F2 through the other door: the pod has no members and no jail state
    // but one child is live (members) while another is an orphan: the orphan
    // goes, the pod stays.
    {
        world w;
        w.make(POD, {CTR, CTR2});
        w.dom(POD + "/" + CTR)->members = 3;
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR2)->action, std::string("retired"));
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("skipped"));
        CHECK(w.alive(POD) && w.alive(POD + "/" + CTR));
    }
    // (f) An intent record with a free lock is the crash orphan: retired, and
    // the leftover state files go.
    {
        world w;
        w.make(POD, {CTR});
        json intent = {{"status", "created"},
                       {"rdom", make_intent_record(w.c.boot(), path_of(POD) + "/" + CTR)}};
        make_state(db, CTR, &intent);
        make_state(db, POD, &intent);
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR)->action, std::string("retired"));
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("retired"));
        CHECK(!fs::exists(db / CTR));
        CHECK(!fs::exists(db / POD));
    }
    // (g) Create in progress: the creator holds the state lock (intent record
    // written, domain open, jail not yet made): the sweep must not touch it.
    {
        world w;
        w.make(POD, {CTR});
        json intent = {{"status", "created"},
                       {"rdom", make_intent_record(w.c.boot(), path_of(POD) + "/" + CTR)}};
        make_state(db, CTR, &intent);
        make_state(db, POD, &intent);
        // The creator: O_EXLOCK on the infra (pod) lock, as create() does.
        int held = ::open((db / POD / "state.lock").c_str(), O_RDWR | O_CLOEXEC);
        CHECK(held >= 0);
        CHECK_EQ(::flock(held, LOCK_EX | LOCK_NB), 0);
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("skipped"));
        CHECK(find_entry(rep, path_of(POD))->reason.find("lock") != std::string::npos);
        CHECK(w.alive(POD));
        CHECK(fs::exists(db / POD / "state.json"));  // state untouched
        // The container below is free and jail-less: its own create is not in
        // progress (a different lock), so it is judged on its own.
        CHECK_EQ(find_entry(rep, path_of(POD) + "/" + CTR)->action, std::string("retired"));
        ::close(held);
        fs::remove_all(db / POD);
        fs::remove_all(db / CTR);
    }
    // (h) The creator killed at the fault point: the kernel releases the lock,
    // and the next sweep reclaims the domain and the state.  Before the kill
    // the same sweep leaves it.
    {
        world w;
        w.make(POD);
        json intent = {{"status", "created"},
                       {"rdom", make_intent_record(w.c.boot(), path_of(POD))}};
        make_state(db, POD, &intent);
        int ready[2];
        CHECK_EQ(::pipe(ready), 0);
        pid_t child = ::fork();
        if (child == 0) {
            ::close(ready[0]);
            int fd = ::open((db / POD / "state.lock").c_str(), O_RDWR);
            if (fd < 0 || ::flock(fd, LOCK_EX | LOCK_NB) != 0) _exit(2);
            char b = 'x';
            (void)!::write(ready[1], &b, 1);
            for (;;) ::pause();  // "paused between RDOM_OPEN and the jail create"
        }
        ::close(ready[1]);
        char b;
        CHECK_EQ(::read(ready[0], &b, 1), ssize_t{1});
        sweep_report before;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &before), 0);
        CHECK_EQ(find_entry(before, path_of(POD))->action, std::string("skipped"));
        CHECK(w.alive(POD));
        ::kill(child, SIGKILL);
        int status = 0;
        CHECK_EQ(::waitpid(child, &status, 0), child);
        CHECK(WIFSIGNALED(status));
        sweep_report after;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &after), 0);
        CHECK_EQ(find_entry(after, path_of(POD))->action, std::string("retired"));
        CHECK(w.dom(POD) == nullptr);
        CHECK(!fs::exists(db / POD));
        ::close(ready[0]);
    }
    // (i) dry run retires nothing.
    {
        world w;
        w.make(POD, {CTR});
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, true}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("retired"));
        CHECK(w.alive(POD) && w.alive(POD + "/" + CTR));
    }
    // (j) A pinned (charged) retired domain stays listed as retired: skipped.
    {
        world w;
        w.make(POD);
        w.dom(POD)->charges = 1;
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("retired"));
        CHECK(w.dom(POD) == nullptr);  // key freed
        // The pinned remnant is retired and listed; a second sweep leaves it.
        sweep_report again;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &again), 0);
        CHECK(again.entries.empty());
    }
    // (k) A state file that does not parse is not ours to judge.
    {
        world w;
        w.make(POD);
        fs::create_directories(db / POD);
        write_text(db / POD / "state.lock", "");
        write_text(db / POD / "state.json", "{ not json");
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("skipped"));
        CHECK(w.alive(POD));
        fs::remove_all(db / POD);
    }
    // (l) A jail-less state directory with other contents (a create that died
    // after its mounts): the domain is reclaimed, the directory is left for
    // `ocijail delete`, which unmounts first.
    {
        world w;
        w.make(POD);
        json intent = {{"status", "created"}};
        make_state(db, POD, &intent);
        fs::create_directories(db / POD / "readonly_root");
        sweep_report rep;
        CHECK_EQ(sweep(w.c, {db, {}, false}, &rep), 0);
        CHECK_EQ(find_entry(rep, path_of(POD))->action, std::string("retired"));
        CHECK(fs::exists(db / POD / "readonly_root"));
        fs::remove_all(db / POD);
    }
    // (m) The report is JSON with a version.
    {
        sweep_report rep;
        rep.entries.push_back({"k", "kept", "r"});
        json j = to_json(rep);
        CHECK_EQ(j["version"].get<int>(), readback_version);
        CHECK_EQ(j["entries"][0]["action"].get<std::string>(), std::string("kept"));
    }
}

// ---- the lock probe itself ----

static void test_probe(const fs::path& tmp) {
    const fs::path db = tmp / "probe";
    // No state root: absent.
    CHECK(state_probe::probe(db, "x").result() == state_probe::kind::absent);
    make_init_lock(db);
    // No container directory: absent, and the probe created nothing.
    CHECK(state_probe::probe(db, "x").result() == state_probe::kind::absent);
    CHECK(!fs::exists(db / "x"));
    make_state(db, "x", nullptr);
    {
        auto p = state_probe::probe(db, "x");
        CHECK(p.result() == state_probe::kind::free);
        // While the probe holds it, another probe finds it busy: the probe is
        // an exclusive hold, so a concurrent create's O_EXLOCK waits and the
        // sweep's verdict stays true through its retire.
        CHECK(state_probe::probe(db, "x").result() == state_probe::kind::busy);
    }
    CHECK(state_probe::probe(db, "x").result() == state_probe::kind::free);
    // Held by someone else: busy, and the probe returns at once (LOCK_NB).
    int fd = ::open((db / "x" / "state.lock").c_str(), O_RDWR);
    CHECK_EQ(::flock(fd, LOCK_EX | LOCK_NB), 0);
    CHECK(state_probe::probe(db, "x").result() == state_probe::kind::busy);
    ::close(fd);
    CHECK(state_probe::probe(db, "x").result() == state_probe::kind::free);
}

int main() {
    char tmpl[] = "/tmp/rdom-runtime-test.XXXXXX";
    const char* d = ::mkdtemp(tmpl);
    if (d == nullptr) {
        std::perror("mkdtemp");
        return 2;
    }
    const fs::path tmp = d;
    test_cpu_ranges();
    test_features();
    test_record_and_stop();
    test_readback_and_evidence();
    test_readback_pod_level_cpu();
    test_finalize(tmp);
    test_finalize_option_a(tmp);
    test_sweep(tmp);
    test_probe(tmp);
    std::error_code ec;
    fs::remove_all(tmp, ec);
    return finish("rdom runtime");
}
