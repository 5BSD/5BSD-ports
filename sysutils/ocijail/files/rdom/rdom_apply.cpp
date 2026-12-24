#include "ocijail/rdom_apply.h"
#include "ocijail/rdom_runtime.h"

#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>

namespace ocijail::rdom {

namespace {

// The default CFS period, remembered for a domain that never had a finite
// quota (CRI-O sends it; the design keeps the last requested period).
constexpr uint64_t default_period_us = 100000;

uint64_t record_period_us(const json& record) {
    if (record.contains("period_us") && record["period_us"].is_number_unsigned())
        return record["period_us"].get<uint64_t>();
    if (record.contains("period_us") && record["period_us"].is_number_integer() &&
        record["period_us"].get<int64_t>() > 0)
        return static_cast<uint64_t>(record["period_us"].get<int64_t>());
    return default_period_us;
}

// A cpu_request resolved to kernel units.
struct target_bandwidth {
    uint64_t quota_ns{RDOM_CPU_UNLIMITED};
    uint64_t period_ns{0};
    bool clamped{false};
    bool finite() const { return quota_ns != RDOM_CPU_UNLIMITED; }
};

int resolve_create(const cpu_request& cpu, target_bandwidth* t, std::string* msg) {
    *t = {};
    if (!cpu.quota_us || *cpu.quota_us == -1) return 0;  // fresh domains are unlimited
    int e = quota_us_to_ns(*cpu.quota_us, &t->quota_ns, &t->clamped);
    if (e != 0) {
        *msg = describe_error(e, "converting the CPU quota");
        return e;
    }
    if (!cpu.period_us) {
        *msg = "a finite CPU quota needs a CPU period";
        return EINVAL;
    }
    e = period_us_to_ns(*cpu.period_us, &t->period_ns);
    if (e != 0) *msg = describe_error(e, "converting the CPU period");
    return e;
}

// The one place a finite quota reaches the kernel.  The mutation check
// (design 6) builds the runtime with OCIJAIL_TEST_SKIP_RDOM_POLICY, which keeps
// every validation and every other call and skips this one; the guest tests
// must then FAIL, which proves they measure enforcement.  It is a compile-time
// define only (never an environment or command-line switch: a runtime knob
// that disables enforcement would be a security-relevant control), and its name
// in the binary fails the shipped-binary scan.
int apply_quota(client& c, const handle& h, uint64_t quota_ns, uint64_t period_ns) {
#ifdef OCIJAIL_TEST_SKIP_RDOM_POLICY
    (void)c;
    (void)h;
    (void)quota_ns;
    (void)period_ns;
    std::fprintf(stderr, "%s: the CPU policy call is skipped\n",
                 "OCIJAIL_TEST_SKIP_RDOM_POLICY");
    return 0;
#else
    return c.set_cpu(h, quota_ns, period_ns);
#endif
}

// The one place a memory limit reaches the kernel on create and update, under
// the same compile-time mutation define as the CPU quota: the mutation build
// skips both policy calls (and the memory readback comparison,
// memory_limit_reads_back), so the guest's memory checks must fail on it too
// (tests/guest-e51.sh MEM_LIMIT_ENFORCED, MEM_OOM_EVIDENCE).  One define, so
// that one MUT build proves both and the shipped-binary scan has one name to
// refuse.
int apply_memory(client& c, const handle& h, uint64_t limit) {
#ifdef OCIJAIL_TEST_SKIP_RDOM_POLICY
    (void)c;
    (void)h;
    (void)limit;
    std::fprintf(stderr, "%s: the memory policy call is skipped\n",
                 "OCIJAIL_TEST_SKIP_RDOM_POLICY");
    return 0;
#else
    return limit == RDOM_MEM_UNLIMITED ? c.clear_memory(h) : c.set_memory(h, limit);
#endif
}

// Whether the domain holds the memory limit that apply_memory was asked to set.
// The mutation build skips the policy call AND this comparison (E5-3 review 2
// M-A): otherwise every memory-limited create and update would fail with EIO
// at the readback, and the mutation would prove only that the readback catches
// a skipped call, not that the guest checks fail on a container that runs
// unlimited.  The shipped build compares.
bool memory_limit_reads_back(const domain_info& info, uint64_t want) {
#ifdef OCIJAIL_TEST_SKIP_RDOM_POLICY
    (void)info;
    (void)want;
    return true;
#else
    return info.mem_limit == want;
#endif
}

// A refused CPU policy call.  EBUSY has three causes the user can act on, and
// the domain says which kernel this is: without RDOM_CAP_CPU_NESTED a quota
// may not nest with another on one chain at all; with it at most
// RDOM_CPU_NEST_MAX (4) limited domains may be on one chain; either way a member
// with a realtime or idle scheduling class cannot be limited.
std::string describe_policy_error(client& c, const handle& h, int err,
                                  const std::string& what) {
    if (err != EBUSY) return describe_error(err, what);
    domain_info info;
    const bool known = c.info(h, &info) == 0;
    std::string why;
    if (known && (info.capabilities & RDOM_CAP_CPU_NESTED) == 0)
        why = "this kernel does not nest CPU quotas (RDOM_CAP_CPU_NESTED is "
              "missing): a domain cannot have a quota while another domain on its "
              "chain has one";
    else
        why = "more than " + std::to_string(RDOM_CPU_NEST_MAX) +
              " CPU quotas on one domain chain (RDOM_CPU_NEST_MAX is " +
              std::to_string(RDOM_CPU_NEST_MAX) + ")";
    return what + ": " + why + ", or a member has a realtime or idle scheduling "
           "class (errno " + std::to_string(err) + ")";
}

}  // namespace

bool key_fits(const std::string& name) {
    return !name.empty() && name.size() <= RDOM_KEY_MAX &&
           name.find_first_of(std::string("/\0", 2)) == std::string::npos;
}

domain_target make_target(const std::string& container_id,
                          const std::string& parent_jail, uint64_t pod_id) {
    domain_target t;
    t.path.push_back(runtime_root_key);
    if (!parent_jail.empty()) {
        t.path.push_back(parent_jail);
        t.pod_id = pod_id;
    }
    t.path.push_back(container_id);
    return t;
}

std::string describe_error(int err, const std::string& what) {
    std::string why;
    switch (err) {
        case ENOSPC:
            why = "the resource domain table is full (sysctl kern.rdom.max) or the "
                  "domain tree is too deep";
            break;
        case EDQUOT:
            why = "a resource domain count limit was reached (sysctl "
                  "kern.rdom.max_per_uid or kern.rdom.max_per_prison)";
            break;
        case ESTALE:
            why = "the domain was retired or its identity changed (the pod domain "
                  "does not match the infra jail)";
            break;
        case EPERM:
            why = "not permitted (creating domains needs PRIV_RDOM_CREATE: root "
                  "outside a jail and capability mode)";
            break;
        case EBUSY:
            why = "a member has a realtime or idle scheduling class, or the CPU quota "
                  "cannot nest with another quota on the domain chain";
            break;
        case EOPNOTSUPP:
            why = "the kernel cannot apply it (CPU bandwidth needs the ULE scheduler)";
            break;
        case EINVAL:
            why = "the kernel refused the value";
            break;
        default:
            why = std::strerror(err);
            break;
    }
    return what + ": " + why + " (errno " + std::to_string(err) + ")";
}

json cpu_record_fields(const cpu_request& applied, bool clamped) {
    json j = json::object();
    if (applied.quota_us) j["quota_us"] = *applied.quota_us;
    if (applied.period_us) j["period_us"] = *applied.period_us;
    j["clamped"] = clamped;
    return j;
}

json memory_record_fields(uint64_t limit) {
    return json{{"mem_limit", limit == RDOM_MEM_UNLIMITED ? json(-1) : json(limit)}};
}

std::optional<uint64_t> read_nswapdev() {
    int n = 0;
    size_t len = sizeof(n);
    if (::sysctlbyname("vm.nswapdev", &n, &len, nullptr, 0) != 0 || len != sizeof(n) || n < 0)
        return std::nullopt;
    return static_cast<uint64_t>(n);
}

std::string describe_memory_busy(uint64_t want, bool first_limit,
                                 std::optional<uint64_t> nswapdev,
                                 uint64_t committed, uint64_t reserved) {
    const std::string limit = "memory limit " + std::to_string(want) + " bytes";
    if (first_limit && nswapdev && *nswapdev != 0)
        return limit + " refused: swap is configured (vm.nswapdev " +
               std::to_string(*nswapdev) +
               "), and memory limits need swap off (rdom(4)) (errno " +
               std::to_string(EBUSY) + ")";
    std::string why = limit + " is below the domain's usage (committed " +
                      std::to_string(committed) + " + reserved " +
                      std::to_string(reserved) + " bytes) or raced a charge";
    if (first_limit && !nswapdev)
        why += ", or swap is configured (vm.nswapdev unreadable; memory limits "
               "need swap off)";
    return why + " (errno " + std::to_string(EBUSY) + ", after three immediate tries)";
}

int create_domain(client& c, const handle& root, const domain_target& target,
                  const cpu_request& cpu, created_domain* out, std::string* msg,
                  const resource_caps& caps, const memory_request& memory,
                  swap_reader swap) {
    if (target.path.size() < 2 || target.path.size() > 3 ||
        target.path[0] != runtime_root_key) {
        *msg = "malformed resource domain path";
        return EINVAL;
    }
    // Resolve and validate the bandwidth before any domain exists.
    target_bandwidth want;
    int e = resolve_create(cpu, &want, msg);
    if (e != 0) return e;
    uint64_t memory_limit = RDOM_MEM_UNLIMITED;
    if (memory.limit_bytes) {
        if (*memory.limit_bytes < -1 ||
            (*memory.limit_bytes > 0 && uint64_t(*memory.limit_bytes) > RDOM_MEM_MAX)) {
            *msg = "invalid memory.limit (must be -1, 0, or at most RDOM_MEM_MAX bytes)";
            return EINVAL;
        }
        if (*memory.limit_bytes > 0) {
            if (!caps.memory_limit) {
                *msg = "memory limit enforcement is unavailable (RDOM_CAP_MEMORY is disabled)";
                return EOPNOTSUPP;
            }
            memory_limit = uint64_t(*memory.limit_bytes);
        }
    }

    // The runtime root, created once.
    handle runtime_root;
    e = c.open_key(root, target.path[0], true, 0, &runtime_root);
    if (e != 0) {
        *msg = describe_error(e, "opening the runtime resource domain");
        return e;
    }
    const handle* parent = &runtime_root;
    handle pod;
    if (target.path.size() == 3) {
        // The pod domain is the infra container's; it must still be the one the
        // infra jail is bound to.  Open-only: a container never makes a pod.
        if (target.pod_id == 0) {
            *msg = "a container's pod domain identity is unknown";
            return EINVAL;
        }
        e = c.open_key(runtime_root, target.path[1], false, target.pod_id, &pod);
        if (e != 0) {
            // The kernel answers ESTALE for an identity the key no longer names,
            // which includes a pod that never had a domain (it predates E5-1).
            *msg = describe_error(
                e, e == ESTALE || e == ENOENT
                       ? "opening the pod resource domain (it is not the infra jail's: "
                         "the pod predates resource domains or was recreated)"
                       : "opening the pod resource domain");
            return e;
        }
        parent = &pod;
        // A quota below a limited pod needs nested quotas (E5-2).  Say so
        // before the kernel is asked, and before any domain is made.
        if (want.finite() && !caps.cpu_nested) {
            domain_info pod_info;
            if (c.info(pod, &pod_info) == 0 && pod_info.cpu_quota != RDOM_CPU_UNLIMITED) {
                *msg = "the pod has a CPU quota, and a container quota below it needs "
                       "nested CPU quotas (RDOM_CAP_CPU_NESTED), which this runtime or "
                       "kernel does not have";
                return EBUSY;
            }
        }
    }
    handle domain;
    uint64_t id = 0;
    e = c.open_key(*parent, target.path.back(), true, 0, &domain, &id);
    if (e != 0) {
        *msg = describe_error(e, "creating the resource domain");
        return e;
    }
    if (want.finite()) {
        e = apply_quota(c, domain, want.quota_ns, want.period_ns);
        if (e != 0) {
            *msg = describe_policy_error(c, domain, e, "setting the CPU quota");
            // Do not leave the domain behind; if even that fails the sweep has it.
            const int r = c.retire(domain, id);
            if (r != 0 && r != ENOENT && r != ESTALE)
                *msg += "; retiring the new domain failed too: " + describe_error(r, "retire") +
                        " (left for the sweep)";
            return e;
        }
    }
    if (memory_limit != RDOM_MEM_UNLIMITED) {
        e = apply_memory(c, domain, memory_limit);
        if (e == 0) {
            domain_info readback;
            e = c.info(domain, &readback);
            if (e == 0 && !memory_limit_reads_back(readback, memory_limit)) e = EIO;
        }
        if (e != 0) {
            // A new domain has no usage: its EBUSY is the swap rule.
            *msg = e == EBUSY ? "setting the memory limit: " +
                                    describe_memory_busy(memory_limit, true, swap(), 0, 0)
                              : describe_error(e, "setting the memory limit");
            const int r = c.retire(domain, id);
            if (r != 0 && r != ENOENT && r != ESTALE)
                *msg += "; retiring the new domain failed too: " + describe_error(r, "retire") +
                        " (left for the sweep)";
            return e;
        }
    }
    out->domain = std::move(domain);
    out->id = id;
    out->clamped = want.clamped;
    out->quota_ns = want.quota_ns;
    out->period_ns = want.period_ns;
    out->memory_limit = memory_limit;
    return 0;
}

namespace {

int open_record_domain(client& c, const json& record, handle* out, uint64_t* id,
                       std::string* msg, const handle* base) {
    handle root;
    int e = base != nullptr ? 0 : c.open_root(&root);
    if (e != 0) {
        *msg = describe_error(e, "opening the resource domain root");
        return e;
    }
    if (!record.contains("key_path") || !record["key_path"].is_string()) {
        *msg = "the state has no resource domain path";
        return EINVAL;
    }
    std::vector<std::string> parts;
    if (!split_key_path(record["key_path"].get<std::string>(), &parts) ||
        parts.empty() || parts[0] != runtime_root_key) {
        *msg = "malformed resource domain path in the state";
        return EINVAL;
    }
    // A record from another boot names domains that went away with that kernel
    // (design 3.4): "already gone", not a lookup that could match a new domain.
    if (record.contains("boot") && record["boot"].is_array() && record["boot"].size() == 2 &&
        record["boot"][0].is_number_unsigned() && record["boot"][1].is_number_unsigned() &&
        (record["boot"][0].get<uint64_t>() != c.boot()[0] ||
         record["boot"][1].get<uint64_t>() != c.boot()[1])) {
        *msg = "the record is from another boot";
        return ESTALE;
    }
    const bool ready = record.value("phase", "") == "ready" && record.contains("id") &&
                       record["id"].is_number_unsigned();
    const uint64_t expected = ready ? record["id"].get<uint64_t>() : 0;
    e = c.open_path(base != nullptr ? *base : root, parts, false, expected, out, id);
    if (e != 0) return e;  // ENOENT/ESTALE are the caller's to interpret
    if (*id == 0) {
        domain_info info;
        e = c.info(*out, &info);
        if (e != 0) return e;
        *id = info.id;
    }
    return 0;
}

}  // namespace

int retire_record_domain(client& c, const json& record, std::string* msg,
                         const handle* base) {
    handle h;
    uint64_t id = 0;
    int e = open_record_domain(c, record, &h, &id, msg, base);
    if (e == ENOENT || e == ESTALE) return 0;
    if (e != 0) {
        if (msg->empty()) *msg = describe_error(e, "opening the resource domain to retire it");
        return e;
    }
    e = c.retire(h, id);
    if (e == ENOENT || e == ESTALE) return 0;
    if (e != 0) *msg = describe_error(e, "retiring the resource domain");
    return e;
}

int update_cpu(client& c, json& record, const cpu_request& req, std::string* msg,
               const handle* base, cpu_snapshot* snapshot) {
    if (req.empty()) return 0;
    handle h;
    uint64_t id = 0;
    int e = open_record_domain(c, record, &h, &id, msg, base);
    if (e != 0) {
        if (msg->empty())
            *msg = describe_error(e, "opening the container's resource domain");
        return e;
    }
    domain_info before;
    e = c.info(h, &before);
    if (e != 0) {
        *msg = describe_error(e, "reading the resource domain");
        return e;
    }
    const bool live_finite = before.cpu_quota != RDOM_CPU_UNLIMITED;
    if (snapshot != nullptr) {
        snapshot->quota_ns = before.cpu_quota;
        snapshot->period_ns = live_finite ? before.cpu_period : 0;
        snapshot->valid = true;
    }

    // Resolve against the live values, not a stale readback (design 4.2).
    target_bandwidth want;
    want.quota_ns = before.cpu_quota;
    want.period_ns = live_finite ? before.cpu_period : 0;
    bool clamped = record.value("clamped", false);
    int64_t quota_us = live_finite ? static_cast<int64_t>(before.cpu_quota / 1000) : -1;
    uint64_t period_us = live_finite ? before.cpu_period / 1000 : record_period_us(record);
    if (req.quota_us) {
        quota_us = *req.quota_us;
        e = quota_us_to_ns(quota_us, &want.quota_ns, &want.clamped);
        if (e != 0) {
            *msg = describe_error(e, "converting the CPU quota");
            return e;
        }
        clamped = want.clamped;
        if (want.finite() && want.period_ns == 0) {
            // Going from unlimited to finite with no period given: the last
            // requested period (or the default).
            period_us = record_period_us(record);
        }
    }
    if (req.period_us) period_us = *req.period_us;
    if (want.finite()) {
        e = period_us_to_ns(period_us, &want.period_ns);
        if (e != 0) {
            *msg = describe_error(e, "converting the CPU period");
            return e;
        }
        // A live quota is the live value unless the request changed it.
        if (!req.quota_us) {
            want.quota_ns = before.cpu_quota;
            quota_us = static_cast<int64_t>(before.cpu_quota / 1000);
        }
    } else {
        want.period_ns = 0;
    }

    // Apply only what differs.  A same-pair call is a no-op in the kernel, but
    // skipping it keeps the unlimited case from touching the domain at all.
    const bool differs = want.quota_ns != before.cpu_quota ||
                         want.period_ns != (live_finite ? before.cpu_period : 0);
    if (differs) {
        e = want.finite() ? apply_quota(c, h, want.quota_ns, want.period_ns)
                          : c.clear_cpu(h);
        if (e != 0) {
            *msg = describe_policy_error(c, h, e, "updating the CPU quota");
            return e;
        }
    }
    domain_info after;
    e = c.info(h, &after);
    if (e == 0 && (after.cpu_quota != want.quota_ns ||
                   after.cpu_period != want.period_ns)) {
        // The kernel says something else than what was asked: someone else (root can)
        // changed the domain, or the kernel clamps.  Put the previous values back
        // and say both.
        const std::string both = "readback quota/period " + std::to_string(after.cpu_quota) +
                                 "/" + std::to_string(after.cpu_period) + " ns, wanted " +
                                 std::to_string(want.quota_ns) + "/" +
                                 std::to_string(want.period_ns) + " ns";
        int back = live_finite ? c.set_cpu(h, before.cpu_quota, before.cpu_period)
                               : c.clear_cpu(h);
        *msg = "CPU quota update did not read back: " + both +
               (back == 0 ? "; previous values restored"
                          : "; restoring the previous values failed (" +
                                describe_error(back, "restore") + ")");
        return EIO;
    }
    if (e != 0) {
        *msg = describe_error(e, "reading the resource domain after the update");
        return e;
    }
    record["quota_us"] = quota_us;
    record["period_us"] = period_us;
    record["clamped"] = clamped;
    return 0;
}

int restore_cpu(client& c, json& record, const json& record_before,
                const cpu_snapshot& snap, std::string* msg, const handle* base) {
    if (!snap.valid) {
        *msg = "no snapshot of the CPU bandwidth to restore";
        return EINVAL;
    }
    handle h;
    uint64_t id = 0;
    int e = open_record_domain(c, record, &h, &id, msg, base);
    if (e != 0) {
        if (msg->empty()) *msg = describe_error(e, "opening the resource domain to restore it");
        return e;
    }
    domain_info now;
    e = c.info(h, &now);
    if (e != 0) {
        *msg = describe_error(e, "reading the resource domain");
        return e;
    }
    const bool finite = snap.quota_ns != RDOM_CPU_UNLIMITED;
    if (now.cpu_quota != snap.quota_ns || (finite && now.cpu_period != snap.period_ns)) {
        // Raw calls, not apply_quota: a restore is not the enforcement under test.
        e = finite ? c.set_cpu(h, snap.quota_ns, snap.period_ns) : c.clear_cpu(h);
        if (e != 0) {
            *msg = describe_error(e, "restoring the CPU quota");
            return e;
        }
        e = c.info(h, &now);
        if (e != 0) {
            *msg = describe_error(e, "reading the resource domain after the restore");
            return e;
        }
    }
    if (now.cpu_quota != snap.quota_ns || (finite && now.cpu_period != snap.period_ns)) {
        *msg = "the CPU bandwidth did not read back after the restore";
        return EIO;
    }
    record = record_before;
    return 0;
}

int update_memory(client& c, json& record, const memory_request& req,
                  std::string* msg, const handle* base, memory_snapshot* snapshot,
                  swap_reader swap) {
    if (req.empty() || *req.limit_bytes == 0) return 0;
    if (*req.limit_bytes < -1 ||
        (*req.limit_bytes > 0 && uint64_t(*req.limit_bytes) > RDOM_MEM_MAX)) {
        *msg = "invalid memory.limit (must be -1, 0, or at most RDOM_MEM_MAX bytes)";
        return EINVAL;
    }
    handle h;
    uint64_t id = 0;
    int e = open_record_domain(c, record, &h, &id, msg, base);
    if (e != 0) {
        if (msg->empty()) *msg = describe_error(e, "opening the container's resource domain");
        return e;
    }
    domain_info before;
    e = c.info(h, &before);
    if (e != 0) {
        *msg = describe_error(e, "reading the resource domain before the memory update");
        return e;
    }
    if (snapshot != nullptr) {
        snapshot->limit = before.mem_limit;
        snapshot->valid = true;
    }
    const uint64_t want = *req.limit_bytes == -1 ? RDOM_MEM_UNLIMITED
                                                   : uint64_t(*req.limit_bytes);
    if (want == before.mem_limit) return 0;

    // A concurrent uncharge can make one EBUSY stale. Retry immediately three
    // times; there is no sleep and a persistent refusal reports live usage.
    for (int attempt = 0; attempt < 3; ++attempt) {
        e = apply_memory(c, h, want);
        if (e != EBUSY) break;
    }
    if (e != 0) {
        if (e == EBUSY) {
            domain_info live;
            if (c.info(h, &live) != 0) live = before;
            const bool first = before.mem_limit == RDOM_MEM_UNLIMITED;
            *msg = "updating the memory limit: " +
                   describe_memory_busy(want, first, first ? swap() : std::nullopt,
                                        live.mem_committed, live.mem_reserved);
        } else {
            *msg = describe_error(e, "updating the memory limit");
        }
        return e;
    }

    domain_info after;
    e = c.info(h, &after);
    if (e != 0 || !memory_limit_reads_back(after, want)) {
        const int read_error = e;
        const int back = apply_memory(c, h, before.mem_limit);
        *msg = "memory limit did not read back: wanted " + std::to_string(want) +
               " bytes, read " +
               (read_error == 0 ? std::to_string(after.mem_limit) : describe_error(read_error, "read")) +
               (back == 0 ? "; previous value restored"
                          : "; restoring the previous value failed (" +
                                describe_error(back, "restore") + ")");
        return read_error == 0 ? EIO : read_error;
    }
    record.update(memory_record_fields(want));
    return 0;
}

int restore_memory(client& c, json& record, const json& record_before,
                   const memory_snapshot& snap, std::string* msg, const handle* base) {
    if (!snap.valid) {
        *msg = "no snapshot of the memory limit to restore";
        return EINVAL;
    }
    handle h;
    uint64_t id = 0;
    int e = open_record_domain(c, record, &h, &id, msg, base);
    if (e != 0) {
        if (msg->empty()) *msg = describe_error(e, "opening the resource domain to restore memory");
        return e;
    }
    domain_info now;
    e = c.info(h, &now);
    if (e != 0) {
        *msg = describe_error(e, "reading the resource domain before memory restore");
        return e;
    }
    if (now.mem_limit != snap.limit) {
        // Raw calls, not apply_memory: a restore is not the enforcement under
        // test.  The usage may have grown above the old limit since the update
        // raised it: EBUSY gets the update's three immediate tries.
        for (int attempt = 0; attempt < 3; ++attempt) {
            e = snap.limit == RDOM_MEM_UNLIMITED ? c.clear_memory(h)
                                                 : c.set_memory(h, snap.limit);
            if (e != EBUSY) break;
        }
        if (e != 0) {
            if (e == EBUSY) {
                domain_info live;
                if (c.info(h, &live) != 0) live = now;
                *msg = "restoring the memory limit to " +
                       (snap.limit == RDOM_MEM_UNLIMITED ? std::string("unlimited")
                                                         : std::to_string(snap.limit) + " bytes") +
                       ": the domain's usage is above it (committed " +
                       std::to_string(live.mem_committed) + " + reserved " +
                       std::to_string(live.mem_reserved) +
                       " bytes) (errno " + std::to_string(e) + ", after three immediate tries)";
            } else {
                *msg = describe_error(e, "restoring the memory limit");
            }
            return e;
        }
        e = c.info(h, &now);
        if (e != 0 || now.mem_limit != snap.limit) {
            *msg = e == 0 ? "memory limit did not read back after restore"
                          : describe_error(e, "reading the resource domain after memory restore");
            return e == 0 ? EIO : e;
        }
    }
    record = record_before;
    return 0;
}

int rollback_update(client& c, json& record, const json& record_before,
                    const cpu_snapshot& cpu, const memory_snapshot& memory,
                    std::string* msg, bool* save, const handle* base) {
    *save = false;
    if (!cpu.valid && !memory.valid) {
        *msg = "no resource policy was changed";
        *save = true;
        record = record_before;
        return 0;
    }
    // Memory first: it was applied last (design 4.1).  The two restores are
    // independent; each keeps its own result and message.
    int mem_e = 0, cpu_e = 0;
    std::string mem_msg, cpu_msg;
    json scratch = record;
    if (memory.valid) mem_e = restore_memory(c, scratch, record_before, memory, &mem_msg, base);
    if (cpu.valid) cpu_e = restore_cpu(c, scratch, record_before, cpu, &cpu_msg, base);
    auto outcome = [](bool valid, int e, const std::string& m, const char* knob) {
        if (!valid) return std::string(knob) + " not changed";
        return e == 0 ? std::string(knob) + " restored"
                      : std::string("restoring the ") + knob + " failed: " + m;
    };
    *msg = outcome(memory.valid, mem_e, mem_msg, "memory limit") + "; " +
           outcome(cpu.valid, cpu_e, cpu_msg, "CPU quota");
    if (mem_e == 0 && cpu_e == 0) {
        record = record_before;
        *save = true;
        return 0;
    }
    // A restore failed: the kernel holds something else than record_before for
    // that knob.  Say what it holds and make the record say the same, so that
    // the state file never claims a value the kernel does not enforce (4.4).
    handle h;
    uint64_t id = 0;
    std::string open_msg;
    int e = open_record_domain(c, record_before, &h, &id, &open_msg, base);
    domain_info live;
    if (e == 0) e = c.info(h, &live);
    if (e != 0) {
        *msg += "; reading the domain after the failed restore failed too (" +
                (open_msg.empty() ? describe_error(e, "read") : open_msg) +
                "): the state file is left as it was";
        return e;
    }
    json fixed = record_before;
    if (mem_e != 0) fixed.update(memory_record_fields(live.mem_limit));
    if (cpu_e != 0) {
        const bool finite = live.cpu_quota != RDOM_CPU_UNLIMITED;
        fixed["quota_us"] = finite ? json(static_cast<int64_t>(live.cpu_quota / 1000)) : json(-1);
        if (finite) fixed["period_us"] = live.cpu_period / 1000;
        // The clamp flag belongs to the value the update applied; the kernel
        // holds that value when the restore of it failed with no change.
        const bool same_as_update = record.contains("quota_us") && record["quota_us"] == fixed["quota_us"];
        fixed["clamped"] = same_as_update && record.value("clamped", false);
    }
    *msg += "; the kernel now holds quota " +
            (live.cpu_quota == RDOM_CPU_UNLIMITED ? std::string("unlimited")
                                                  : std::to_string(live.cpu_quota) + "/" +
                                                        std::to_string(live.cpu_period) + " ns") +
            ", memory limit " +
            (live.mem_limit == RDOM_MEM_UNLIMITED ? std::string("unlimited")
                                                  : std::to_string(live.mem_limit) + " bytes") +
            ", and the state records it";
    record = fixed;
    *save = true;
    return mem_e != 0 ? mem_e : cpu_e;
}

#ifdef OCIJAIL_TEST_RDOM_FAULT_POINT
void fault_point(const std::filesystem::path& root, const std::string& id,
                 const char* stage) {
    const char* armed = std::getenv("OCIJAIL_TEST_RDOM_FAULT");
    if (armed == nullptr || std::strcmp(armed, stage) != 0) return;
    std::fprintf(stderr, "%s: paused at %s\n", "OCIJAIL_TEST_RDOM_FAULT_POINT", stage);
    const std::string suffix = std::strcmp(stage, "pre") == 0 ? "" : std::string(".") + stage;
    const auto reached = (root / ("fault." + id + suffix + ".reached")).string();
    const auto go = (root / ("fault." + id + suffix + ".go")).string();
    ::mkfifo(reached.c_str(), 0600);
    ::mkfifo(go.c_str(), 0600);
    int fd = ::open(reached.c_str(), O_WRONLY);  // until a test reads it
    if (fd >= 0) {
        (void)!::write(fd, "x", 1);
        ::close(fd);
    }
    fd = ::open(go.c_str(), O_RDONLY);  // until a test writes it
    if (fd >= 0) {
        char b;
        (void)!::read(fd, &b, 1);
        ::close(fd);
    }
}
#endif

retire_result retire_for_delete(client& c, json& record, std::string* msg,
                                int max_attempts) {
    int e = 0;
#ifdef OCIJAIL_TEST_RDOM_FAULT_POINT
    // Test builds only: fail the first retire once if the named file exists.
    if (const char* f = std::getenv("OCIJAIL_TEST_RETIRE_FAIL_ONCE");
        f != nullptr && ::unlink(f) == 0) {
        *msg = std::string("OCIJAIL_TEST_RDOM_FAULT_POINT: retire failed (injected)");
        e = EINTR;
    }
#endif
    if (e == 0) e = retire_record_domain(c, record, msg);
    if (e == 0) return retire_result::done;
    return note_retire_failure(record, max_attempts);
}

retire_result note_retire_failure(json& record, int max_attempts) {
    const int n = record.value("retire_attempts", 0) + 1;
    record["retire_attempts"] = n;
    return n >= max_attempts ? retire_result::gave_up : retire_result::retry;
}

bool jail_belongs_to_record(client& c, const json& record, std::optional<uint64_t> jail_rdom_id,
                            std::string* why) {
    if (!jail_rdom_id) {
        *why = "the jail has no resource domain id";
        return false;
    }
    handle h;
    uint64_t id = 0;
    std::string msg;
    const int e = open_record_domain(c, record, &h, &id, &msg, nullptr);
    if (e != 0) {
        *why = "this container's domain cannot be opened: " +
               (msg.empty() ? describe_error(e, "opening it") : msg);
        return false;
    }
    if (*jail_rdom_id != id) {
        *why = "its domain is " + std::to_string(*jail_rdom_id) + ", this container's is " +
               std::to_string(id);
        return false;
    }
    return true;
}

bool record_has_quota(const json& state) {
    if (!state.is_object() || !state.contains("rdom") || !state["rdom"].is_object())
        return false;
    const auto& r = state["rdom"];
    return r.contains("quota_us") && r["quota_us"].is_number_integer() &&
           r["quota_us"].get<int64_t>() > 0;
}

bool chain_has_quota(client& c, const json& record) {
    if (!record.is_object() || !record.contains("key_path")) return false;
    chain_t chain;
    if (read_chain(c, record, &chain) != 0) return false;
    for (const auto& entry : chain)
        if (entry.info.cpu_quota != RDOM_CPU_UNLIMITED) return true;
    return false;
}

void rethrow_attach_error(const std::system_error& e, const json& state) {
    if (e.code().value() == EPERM) {
        bool limited = record_has_quota(state);
        if (!limited && state.is_object() && state.contains("rdom") &&
            state["rdom"].is_object()) {
            // The container has no quota of its own: a pod quota above it limits
            // the chain just the same.  Asked only on this error path.
            int err = 0;
            if (auto device = open_real_device(&err)) {
                client c(*device);
                limited = chain_has_quota(c, state["rdom"]);
            }
        }
        if (limited)
            throw std::runtime_error(
                "process has a realtime or idle scheduling class; a CPU quota on "
                "this container or its pod forbids it (" + std::string(e.what()) + ")");
    }
    throw e;
}

}  // namespace ocijail::rdom
