// An in-process emulation of /dev/rdom for the unit tests and the fake side of
// the conformance suite.  It is test code only: it is linked into test
// programs and never into the shipped ocijail (the shipped-binary scan checks
// for its symbols).
//
// It models the dev kernel (kern_rdom.c, kern_rdom_cpu.c, slices E0-E2) and,
// with memory_supported, the E4a memory knob (EBUSY below committed + reserved,
// the oomerr counters a test sets):
// request validation, keys, identities that are never reused, recursive
// retire, the one-quota-per-chain rule, the entry and per-uid limits, and the
// states a test needs to set from outside (members, jails, charged pages).  Where
// the kernel's behaviour is not modelled the conformance suite finds the
// difference.
#pragma once

#include <errno.h>
#include <sys/rdom.h>

#include <cstring>
#include <map>
#include <memory>
#include <set>
#include <vector>
#include <string>

#include "ocijail/rdom_client.h"

namespace ocijail::rdom {

class fake_device final : public device {
   public:
    struct dom {
        uint64_t id{};
        dom* parent{};
        uint32_t depth{};
        std::string key;
        bool retired{};
        bool keyed{};
        uint64_t handles{};
        uint64_t members{};
        uint64_t prisons{};
        uint64_t charges{};
        uint64_t mem_failcnt{};
        uint64_t mem_committed{};
        uint64_t mem_reserved{};
        uint64_t mem_limit{RDOM_MEM_UNLIMITED};
        // The E4a SIGBUS BUS_OOMERR counters of the domain's own processes
        // (a test raises them as a refused fault would).
        uint64_t mem_oomerr{};
        uint64_t mem_oomerr_foreign{};
        bool cpu_has{};
        uint64_t cpu_quota{RDOM_CPU_UNLIMITED};
        uint64_t cpu_period{};
        uint64_t cpu_usage{};
        uint32_t cpu_below{};
        std::map<std::string, dom*> by_key;
        std::map<uint64_t, dom*> by_id;
    };

    // Kernel limits (sysctl kern.rdom.*) and facts.
    unsigned max_entries{16384};
    unsigned max_per_uid{1024};
    bool ule{true};
    uint64_t features{RDOM_CAP_CPU_BANDWIDTH};
    bool memory_supported{false};  // dev before E4a: EOPNOTSUPP
    // vm.nswapdev: the first limit of a domain is EBUSY while swap is
    // configured (rdom_mem_set_limit), whatever the usage.
    unsigned nswapdev{0};
    bool privileged{true};         // PRIV_RDOM_CREATE
    // The kernel's RDOM_CPU_NEST_MAX (E2N): at most this many limited domains
    // on one chain when features has RDOM_CAP_CPU_NESTED.
    unsigned nest_max{4};
    // Successful or refused CPU policy calls that reached the claim rule (a test
    // asserts that a refusal made before any kernel call made none).
    unsigned policy_calls{0};

    fake_device() {
        root_.id = 1;
        root_.depth = 0;
        boot_[0] = 0x1122334455667788ULL;
        boot_[1] = 0x99aabbccddeeff00ULL;
    }

    // ---- test-side controls (what a guest does with processes and jails)
    dom* find(const std::string& path) {
        dom* d = &root_;
        size_t start = 0;
        while (start <= path.size()) {
            size_t slash = path.find('/', start);
            std::string part = path.substr(
                start, slash == std::string::npos ? slash : slash - start);
            auto it = d->by_key.find(part);
            if (it == d->by_key.end()) return nullptr;
            d = it->second;
            if (slash == std::string::npos) break;
            start = slash + 1;
        }
        return d;
    }
    unsigned count() const { return entries_; }
    size_t open_fds() const { return fds_.size(); }
    unsigned uid_made() const { return uid_made_; }

    // ---- device
    int ioctl(unsigned long cmd, void* request) override {
        switch (cmd) {
            case RDOM_ROOT: return op_root(static_cast<rdom_root*>(request));
            case RDOM_OPEN: return op_open(static_cast<rdom_open*>(request));
            case RDOM_INFO: return op_info(static_cast<rdom_info*>(request));
            case RDOM_NEXT: return op_next(static_cast<rdom_next*>(request));
            case RDOM_RETIRE:
                return op_retire(static_cast<rdom_retire*>(request));
            case RDOM_POLICY:
                return op_policy(static_cast<rdom_policy*>(request));
        }
        return ENOTTY;
    }
    int close(int fd) override {
        auto it = fds_.find(fd);
        if (it == fds_.end()) return EBADF;
        dom* d = it->second;
        fds_.erase(it);
        d->handles--;
        reap(d);
        return 0;
    }

   private:
    static bool zero(const void* p, size_t n) {
        const unsigned char* b = static_cast<const unsigned char*>(p);
        while (n-- > 0)
            if (*b++ != 0) return false;
        return true;
    }
    bool same_boot(const uint64_t b[2]) const {
        return b[0] == boot_[0] && b[1] == boot_[1];
    }
    int new_fd(dom* d) {
        int fd = next_fd_++;
        fds_[fd] = d;
        d->handles++;
        return fd;
    }
    dom* get(int fd) {
        auto it = fds_.find(fd);
        return it == fds_.end() ? nullptr : it->second;
    }
    // A retired domain is reclaimed when nothing holds it: no handle, no
    // member, no jail, no charged page, no child (the kernel's RDOM_REFS).
    static bool refs(const dom* d) {
        return d->handles + d->members + d->prisons + d->charges +
               d->by_id.size();
    }
    void reap(dom* d) {
        while (d != &root_ && d->retired && refs(d) == 0) {
            dom* parent = d->parent;
            unlink(d);
            d = parent;
        }
    }
    void unlink(dom* d) {
        if (d->keyed) {
            d->parent->by_key.erase(d->key);
            d->keyed = false;
        }
        if (d->cpu_has) adjust_below(d, -1);
        d->parent->by_id.erase(d->id);
        entries_--;
        uid_made_--;
        owned_.erase(d->id);
    }
    // The longest run of limited domains on a path below d (the kernel's
    // rdom_cpu_depth_below).
    static unsigned limited_run_below(const dom* d) {
        unsigned best = 0;
        for (const auto& kv : d->by_id) {
            const dom* c = kv.second;
            unsigned n = (c->cpu_has ? 1u : 0u) + limited_run_below(c);
            if (n > best) best = n;
        }
        return best;
    }
    void adjust_below(dom* d, int delta) {
        for (dom* a = d->parent; a != nullptr && a != &root_; a = a->parent)
            a->cpu_below += delta;
    }
    void retire_rec(dom* d) {
        std::vector<dom*> kids;
        for (auto& kv : d->by_id) kids.push_back(kv.second);
        for (dom* c : kids) retire_rec(c);
        if (!d->retired) {
            d->retired = true;
            if (d->keyed) {
                d->parent->by_key.erase(d->key);
                d->keyed = false;
            }
        }
        if (refs(d) == 0 && d != &root_) unlink(d);
    }
    void fill(const dom* d, rdom_state* st) {
        std::memset(st, 0, sizeof(*st));
        st->boot[0] = boot_[0];
        st->boot[1] = boot_[1];
        st->id = d->id;
        st->parent_id = d->parent ? d->parent->id : 0;
        st->prisons = d->prisons;
        st->handles = d->handles;
        st->children = d->by_id.size();
        st->capabilities = features;
        st->state = d->retired ? RDOM_STATE_RETIRED : RDOM_STATE_ALIVE;
        st->depth = d->depth;
        st->key_len = static_cast<uint32_t>(d->key.size());
        std::memcpy(st->key, d->key.data(), d->key.size());
        st->members = d->members;
        st->mem_limit = d->mem_limit;
        st->mem_committed = d->mem_committed;
        st->mem_reserved = d->mem_reserved;
        st->mem_failcnt = d->mem_failcnt;
        st->mem_oomerr = d->mem_oomerr;
        st->mem_oomerr_foreign = d->mem_oomerr_foreign;
        st->charges = d->charges;
        st->cpu_quota = d->cpu_has ? d->cpu_quota : RDOM_CPU_UNLIMITED;
        st->cpu_period = d->cpu_has ? d->cpu_period : 0;
        st->cpu_usage_ns = d->cpu_usage;
    }

    int op_root(rdom_root* r) {
        if (r->version != RDOM_VERSION || r->size != sizeof(*r) ||
            r->reserved0 != 0 || !zero(r->reserved, sizeof(r->reserved)))
            return EINVAL;
        if (!privileged) return EPERM;
        r->fd = new_fd(&root_);
        r->boot[0] = boot_[0];
        r->boot[1] = boot_[1];
        r->id = root_.id;
        return 0;
    }

    int op_open(rdom_open* r) {
        if (r->version != RDOM_VERSION || r->size != sizeof(*r) ||
            (r->flags & ~RDOM_CREATE) != 0 || r->key_len == 0 ||
            r->key_len > RDOM_KEY_MAX ||
            !zero(r->reserved, sizeof(r->reserved)) ||
            !zero(r->key + r->key_len, RDOM_KEY_MAX - r->key_len))
            return EINVAL;
        const bool create = (r->flags & RDOM_CREATE) != 0;
        if (r->expected_id != 0 && create) return EINVAL;
        if (!same_boot(r->boot)) return ESTALE;
        dom* parent = get(r->parent_fd);
        if (parent == nullptr) return EBADF;
        if (create && !privileged) return EPERM;
        const std::string key(reinterpret_cast<const char*>(r->key),
                              r->key_len);
        if (parent->retired) return ESTALE;
        auto it = parent->by_key.find(key);
        dom* rd = it == parent->by_key.end() ? nullptr : it->second;
        if (r->expected_id != 0 && r->expected_id >= next_id_) return EINVAL;
        if (r->expected_id != 0 && (rd == nullptr || rd->id != r->expected_id))
            return ESTALE;
        if (rd == nullptr && !create) return ENOENT;
        if (rd == nullptr) {
            if (entries_ >= max_entries || parent->depth >= RDOM_DEPTH_MAX)
                return ENOSPC;
            if (max_per_uid == 0 || uid_made_ >= max_per_uid) return EDQUOT;
            auto nd = std::make_unique<dom>();
            rd = nd.get();
            rd->id = next_id_++;
            rd->parent = parent;
            rd->depth = parent->depth + 1;
            rd->key = key;
            rd->keyed = true;
            parent->by_key[key] = rd;
            parent->by_id[rd->id] = rd;
            entries_++;
            uid_made_++;
            owned_[rd->id] = std::move(nd);
        }
        r->id = rd->id;
        r->fd = new_fd(rd);
        return 0;
    }

    int op_info(rdom_info* r) {
        if (r->version != RDOM_VERSION || r->size != sizeof(*r) ||
            r->reserved0 != 0 || !zero(&r->state, sizeof(r->state)))
            return EINVAL;
        dom* d = get(r->fd);
        if (d == nullptr) return EBADF;
        fill(d, &r->state);
        return 0;
    }

    int op_next(rdom_next* r) {
        if (r->version != RDOM_VERSION || r->size != sizeof(*r) ||
            r->reserved0 != 0 || !zero(r->reserved, sizeof(r->reserved)) ||
            !zero(&r->state, sizeof(r->state)))
            return EINVAL;
        dom* d = get(r->fd);
        if (d == nullptr) return EBADF;
        if (r->cursor == UINT64_MAX) return ENOENT;
        auto it = d->by_id.lower_bound(r->cursor + 1);
        if (it == d->by_id.end()) return ENOENT;
        fill(it->second, &r->state);
        r->cursor = it->second->id;
        return 0;
    }

    int op_retire(rdom_retire* r) {
        if (r->version != RDOM_VERSION || r->size != sizeof(*r) ||
            r->reserved0 != 0 || !zero(r->reserved, sizeof(r->reserved)))
            return EINVAL;
        dom* d = get(r->fd);
        if (d == nullptr) return EBADF;
        if (!same_boot(r->boot) || r->id != d->id) return ESTALE;
        if (d == &root_) return EPERM;
        retire_rec(d);
        return 0;
    }

    int op_policy(rdom_policy* r) {
        if (r->version != RDOM_VERSION || r->size != sizeof(*r) ||
            !zero(r->reserved, sizeof(r->reserved)))
            return EINVAL;
        dom* d = get(r->fd);
        if (d == nullptr) return EBADF;
        switch (r->knob) {
            case RDOM_KNOB_CPU_BANDWIDTH:
                return cpu_set(d, r->value, r->value2);
            case RDOM_KNOB_CPU_WEIGHT:
                if (r->value2 != 0) return EINVAL;
                return EOPNOTSUPP;
            case RDOM_KNOB_MEMORY:
                if (r->value2 != 0) return EINVAL;
                if (!memory_supported) return EOPNOTSUPP;
                if (r->value != RDOM_MEM_UNLIMITED && r->value > RDOM_MEM_MAX)
                    return EINVAL;
                // rdom_mem_set_limit(): the first limit while swap is
                // configured is EBUSY; a lowering below committed + reserved is
                // EBUSY; a limit not below the old one is always accepted.
                if (d->mem_limit == RDOM_MEM_UNLIMITED &&
                    r->value != RDOM_MEM_UNLIMITED && nswapdev != 0)
                    return EBUSY;
                if (r->value != RDOM_MEM_UNLIMITED && r->value < d->mem_limit &&
                    d->mem_committed + d->mem_reserved > r->value)
                    return EBUSY;
                d->mem_limit = r->value;
                return 0;
        }
        return EINVAL;
    }

    int cpu_set(dom* d, uint64_t quota, uint64_t period) {
        if (quota == RDOM_CPU_UNLIMITED) {
            if (period != 0) return EINVAL;
        } else if (period < RDOM_CPU_PERIOD_MIN ||
                   period > RDOM_CPU_PERIOD_MAX || quota < RDOM_CPU_QUOTA_MIN ||
                   quota > RDOM_CPU_QUOTA_MAX) {
            return EINVAL;
        }
        if (!ule) return EOPNOTSUPP;
        if (quota == RDOM_CPU_UNLIMITED) {
            if (d->cpu_has) {
                d->cpu_has = false;
                d->cpu_quota = RDOM_CPU_UNLIMITED;
                d->cpu_period = 0;
                adjust_below(d, -1);
            }
            return 0;
        }
        // rdom_cpu_claim: the root cannot carry one; a domain with a group
        // keeps it.  Without RDOM_CAP_CPU_NESTED (dev E2) a limited descendant
        // or ancestor is EBUSY; with it (E2N) the limited ancestors, the domain
        // and the longest run of limited descendants may be RDOM_CPU_NEST_MAX
        // levels at most, else EBUSY.
        if (d == &root_) return EINVAL;
        policy_calls++;
        if (!d->cpu_has) {
            if ((features & RDOM_CAP_CPU_NESTED) == 0) {
                if (d->cpu_below != 0) return EBUSY;
                for (dom* a = d->parent; a != nullptr && a != &root_; a = a->parent)
                    if (a->cpu_has) return EBUSY;
            } else {
                unsigned above = 0;
                for (dom* a = d->parent; a != nullptr && a != &root_; a = a->parent)
                    if (a->cpu_has) above++;
                if (above + 1 + limited_run_below(d) > nest_max) return EBUSY;
            }
            d->cpu_has = true;
            adjust_below(d, +1);
        }
        d->cpu_quota = quota;
        d->cpu_period = period;
        return 0;
    }

    dom root_;
    uint64_t boot_[2]{};
    std::map<int, dom*> fds_;
    std::map<uint64_t, std::unique_ptr<dom>> owned_;
    int next_fd_{100};
    uint64_t next_id_{2};
    unsigned entries_{0};
    unsigned uid_made_{0};


};

}  // namespace ocijail::rdom
