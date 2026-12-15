// The CPU-quota part of an OCI resources request, parsed and validated apart
// from any kernel call (design kubernetes-e5-runtime-enforcement.md, 2.2 and
// 4.2).  Header only, so the parser is unit-tested on any host.
#pragma once

#include <cstdint>
#include <optional>

namespace ocijail {

// What the running kernel can enforce.  E5-1 enabled the CPU quota
// (RDOM_CAP_CPU_BANDWIDTH); E5-2 adds nested quotas (a pod quota above its
// containers' quotas), which need RDOM_CAP_CPU_NESTED as well; memory stays
// rejected.  Default constructed: nothing, which is how every request was
// validated before E5-1.
struct resource_caps {
    bool cpu_quota{false};
    // Quotas may nest on one domain chain (the effective quota is the least on
    // the chain, at most RDOM_CPU_NEST_MAX limited levels).  Implies cpu_quota.
    bool cpu_nested{false};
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
