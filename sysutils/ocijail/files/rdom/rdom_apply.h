// Applying a CPU quota (E5-1) and a memory limit (E5-3) through a resource
// domain: create the domain of a container, change its bandwidth and limit on
// update with verification and rollback, retire it on delete.  Everything works on an rdom `client`, so the unit tests run it
// against the in-process fake and the conformance run against /dev/rdom.
//
// Design kubernetes-e5-runtime-enforcement.md: 3.1 (topology), 3.3 (the pod
// domain is created unlimited), 3.4 (create, delete), 4.1 (order and errnos),
// 4.2 (update with verified readback).
#pragma once

#include <filesystem>
#include <optional>
#include <string>
#include <system_error>
#include <vector>

#include "nlohmann/json.hpp"

#include "ocijail/rdom_client.h"
#include "ocijail/rdom_cpu.h"

namespace ocijail::rdom {

using json = nlohmann::json;

// Where a container's domain lives: the runtime root, then the pod domain
// (the infra container's key; absent for the infra container itself, whose
// domain is the pod domain), then the container.
struct domain_target {
    std::vector<std::string> path;
    // The identity the pod component must still name (the rdom_id of the infra
    // jail), 0 if the container has no pod component.
    uint64_t pod_id{0};
};

// parent_jail is the `org.freebsd.parentJail` annotation (the sandbox id), or
// empty for an infra or stand-alone container.
domain_target make_target(const std::string& container_id,
                          const std::string& parent_jail, uint64_t pod_id);

// The result of creating a domain.
struct created_domain {
    handle domain;
    uint64_t id{0};
    bool clamped{false};
    // What was set, in the kernel's units (RDOM_CPU_UNLIMITED / 0 if nothing).
    uint64_t quota_ns{0};
    uint64_t period_ns{0};
    uint64_t memory_limit{RDOM_MEM_UNLIMITED};
};

// A name is usable as one domain key: 1 to RDOM_KEY_MAX bytes, no '/' or NUL.
bool key_fits(const std::string& name);

// A message for a failed domain operation that names the limit or the rule
// behind the errno (design 3.4, 4.1).  `what` says which step.
std::string describe_error(int err, const std::string& what);

// vm.nswapdev, or nullopt if it cannot be read.  A memory limit can exist only
// while no swap is configured: the FIRST limit of a domain is EBUSY while swap
// is configured, and EBUSY is also the answer to a limit below the usage
// (rdom(4)), so the messages read it to say which.
std::optional<uint64_t> read_nswapdev();
using swap_reader = std::optional<uint64_t> (*)();

// RDOM_OPEN the chain (creating what does not exist), then set the CPU
// bandwidth of the new domain.  The caller has written the intent record and
// holds the state lock.  On any error after the domain was created it is
// retired again before returning, so a failed create leaves nothing behind
// (the sweep covers a crash).  Returns 0 or an errno, with *msg filled.
//
// The pod domain of a container must exist and keep the identity in
// target.pod_id (ESTALE otherwise).  This applies whatever quota `cpu` carries
// to the domain it creates, an infra container's pod domain included: ocijail
// cannot tell an infra container from a stand-alone one.  That E5-1 applies no
// pod quota (design 3.3) rests on CRI-O, which sends the neutral triple for
// every sandbox, and on the kernel refusing a nested quota (EBUSY).  An infra
// container's memory.limit is likewise the pod domain's limit (E5-3): CRI-O
// sends the kubelet's declared-all aggregate or nothing (design 3.3).
//
// A positive memory.limit (with caps.memory_limit) is set after the CPU
// bandwidth and read back; a refusal retires the new domain.  `swap` reads
// vm.nswapdev for the message of an EBUSY (swap configured).
int create_domain(client& c, const handle& root, const domain_target& target,
                  const cpu_request& cpu, created_domain* out, std::string* msg,
                  const resource_caps& caps = {}, const memory_request& memory = {},
                  swap_reader swap = read_nswapdev);

// Fields the state record keeps after a successful create or update.
json cpu_record_fields(const cpu_request& applied, bool clamped);
json memory_record_fields(uint64_t limit);

// `base`, when given, is the domain the record's key path is relative to
// (default: the root domain); the conformance suite works under a private key.
//
// Retire the domain a state record names (identity match when the record is
// ready; by key when it is an intent).  An absent or already retired domain is
// success (ENOENT, ESTALE).  Other errors are returned.
int retire_record_domain(client& c, const json& record, std::string* msg,
                         const handle* base = nullptr);

// Retire for `ocijail delete` (review 2 M2): like retire_record_domain, but a
// failure is counted in the record (`retire_attempts`) and answered "retry" until
// `max_attempts`, so the caller can keep the state and fail the delete (CRI-O's
// retry retries the retire).  After max_attempts the answer is "gave_up": the
// domain is left to the sweep, which runs once at CRI-O start.  A retire of
// something already gone is "done".
enum class retire_result { done, retry, gave_up };
// Count one failed retire in the record and say whether to retry or give up.
retire_result note_retire_failure(json& record, int max_attempts = 5);

// Is a jail (found by name) the one this record's create made?  True only when the
// jail's rdom_id is the id of the domain at the record's key path (review 2 R-M1).
// A jail without a domain id, a domain that is gone, or any lookup error is "not
// ours": a jail removed by mistake is worse than one left behind.  `why` says which.
bool jail_belongs_to_record(client& c, const json& record, std::optional<uint64_t> jail_rdom_id,
                            std::string* why);
retire_result retire_for_delete(client& c, json& record, std::string* msg,
                                int max_attempts = 5);

// Change the CPU bandwidth of the record's domain (design 4.2): resolve "no
// change" against the live values, apply, read back, compare every field, and
// put the previous values back if the readback differs.  `record` is updated
// (quota_us, period_us, clamped) on success.  Returns 0 or an errno, with *msg
// filled; on failure the record is unchanged.
//
// `before`, if given, receives the domain's live bandwidth as read before the
// change (set even when the change then fails), for restore_cpu.
struct cpu_snapshot {
    uint64_t quota_ns{RDOM_CPU_UNLIMITED};
    uint64_t period_ns{0};
    bool valid{false};
};
int update_cpu(client& c, json& record, const cpu_request& req, std::string* msg,
               const handle* base = nullptr, cpu_snapshot* before = nullptr);

// Put the domain back to a snapshot taken by update_cpu, and the record to what
// it was (`record_before`).  The values come from the kernel's own state before
// the change, never from the record: a record has no quota_us when the container
// was created without one.  Verified by readback.  Returns 0 or an errno.
int restore_cpu(client& c, json& record, const json& record_before,
                const cpu_snapshot& snap, std::string* msg, const handle* base = nullptr);

struct memory_snapshot {
    uint64_t limit{RDOM_MEM_UNLIMITED};
    bool valid{false};
};

// The message of a memory limit the kernel refused with EBUSY (after the three
// immediate tries).  first_limit: the domain had no limit before.  nswapdev as
// read_nswapdev() returned it.  committed/reserved: the live usage.
std::string describe_memory_busy(uint64_t want, bool first_limit,
                                 std::optional<uint64_t> nswapdev,
                                 uint64_t committed, uint64_t reserved);

// Apply and verify a memory limit update, resolving it through the live domain
// state (design 4.2): an absent request or 0 is "no change", -1 clears the
// limit, a positive value is the new limit; a value equal to the live one is
// not applied.  EBUSY gets three immediate retries (no sleep: an EBUSY can be
// spurious, E1), then fails with the live usage or the swap cause in the
// message.  On a readback mismatch the previous kernel value is restored.  The
// record is updated (mem_limit) only on success.
int update_memory(client& c, json& record, const memory_request& req,
                  std::string* msg, const handle* base = nullptr,
                  memory_snapshot* before = nullptr,
                  swap_reader swap = read_nswapdev);
// Put the memory limit back to a snapshot taken by update_memory and the
// record to `record_before`.  EBUSY (the usage grew above the old limit
// meanwhile) gets the same three immediate retries.  Verified by readback.
int restore_memory(client& c, json& record, const json& record_before,
                   const memory_snapshot& snap, std::string* msg,
                   const handle* base = nullptr);

// The undo of a failed `ocijail update` (design 4.2 step 3, 4.4): restore the
// memory limit, then the CPU bandwidth, each from its snapshot (an invalid
// snapshot is a knob the update did not reach), each independently, so that a
// failure of one never hides the other's.
//
// Both restored: `record` becomes `record_before`, *save is true, returns 0.
// Otherwise the domain is read again and the record is made to say what the
// kernel holds (the restored knob's fields from `record_before`, the other's
// from the live domain), *save is true, and the first restore errno is
// returned; if even that read fails, *save is false (the caller leaves the
// state file as it was) and the read's errno is returned.  *msg names every
// restore's outcome either way.
int rollback_update(client& c, json& record, const json& record_before,
                    const cpu_snapshot& cpu, const memory_snapshot& memory,
                    std::string* msg, bool* save, const handle* base = nullptr);

// A jail attach (ocijail start, exec, the create child) into a domain with a
// quota fails with EPERM when the attaching process has a realtime or idle
// scheduling class (design 4.1).  The message says why; any other failure is
// rethrown unchanged.  `state` is the container's state document.
#ifdef OCIJAIL_TEST_RDOM_FAULT_POINT
// Test builds only (design 3.4 and 6): pause create between the domain and the
// jail, holding the state lock.  `root` is the state database directory; the
// fifos <root>/fault.<id>.reached and <root>/fault.<id>.go are made there (not in
// the container's own state directory, which the sweep treats as content).  The
// pause announces itself by writing a byte to .reached (blocking until a reader
// has it open) and then waits for a byte on .go; it pauses only if the
// environment variable OCIJAIL_TEST_RDOM_FAULT names this stage ("pre": before
// jail::create, fifos .reached/.go; "post": after it and before the jid is saved,
// fifos .post.reached/.post.go), so the same binary serves ordinary creates; a test that kills the process
// here leaves the intent record and the domain exactly as a crash does.
void fault_point(const std::filesystem::path& root, const std::string& id,
                 const char* stage);
#endif

// The domain the state's record names, or any ancestor up to the pod, has a CPU
// quota (a container with no quota of its own under a limited pod is limited
// too, E5-2).  A record whose domain is gone, or no record, is not limited.
bool chain_has_quota(client& c, const json& record);
// EPERM at attach names the scheduling class when the record's own quota or the
// chain it joins (read through /dev/rdom) has one.
[[noreturn]] void rethrow_attach_error(const std::system_error& e, const json& state);
bool record_has_quota(const json& state);

}  // namespace ocijail::rdom
