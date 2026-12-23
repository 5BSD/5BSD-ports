// The CPU-quota part of an OCI resources request, parsed and validated apart
// from any kernel call (design kubernetes-e5-runtime-enforcement.md, 2.2 and
// 4.2).  Header only, so the parser is unit-tested on any host.
#pragma once

#include <cstdint>
#include <optional>

namespace ocijail {

// What the running kernel can enforce.  CPU bandwidth and nesting depend on
// their respective kernel feature bits; memory limits depend on
// RDOM_CAP_MEMORY, which the owner-controlled kernel flip keeps absent until
// E4a guest qualification and exact OOM counter proof.  Default constructed:
// nothing, which is how every request was validated before E5-1.
struct resource_caps {
    bool cpu_quota{false};
    // Quotas may nest on one domain chain (the effective quota is the least on
    // the chain, at most RDOM_CPU_NEST_MAX limited levels).  Implies cpu_quota.
    bool cpu_nested{false};
    // Memory limits require RDOM_CAP_MEMORY. Older or disabled kernels do not
    // advertise it, so positive limits remain fail-closed.
    bool memory_limit{false};
};

struct memory_request {
    // OCI memory.limit in bytes.  Zero means unlimited on create and no change
    // on update; the call-site resolves those distinct meanings.
    std::optional<int64_t> limit_bytes;
    bool empty() const { return !limit_bytes; }
};

// A requested change to the CPU bandwidth of a domain, in the OCI and CRI unit
// (microseconds).  An absent member is "no change" (update) or "not given"
// (create).  quota_us is -1 (unlimited) or at least 1000; period_us is
// 1000..1000000.  Zero is never stored: the parser resolves it.
struct cpu_request {
    std::optional<int64_t> quota_us;
    std::optional<uint64_t> period_us;
    bool empty() const { return !quota_us && !period_us; }
};

inline constexpr int64_t cpu_quota_min_us = 1000;
inline constexpr uint64_t cpu_period_min_us = 1000;
inline constexpr uint64_t cpu_period_max_us = 1000000;

}  // namespace ocijail
