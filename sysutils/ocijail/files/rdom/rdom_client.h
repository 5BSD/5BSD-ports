// Resource-domain (rdom(4)) client for ocijail.  E5-0: plumbing only.
//
// ocijail is the one rdom client of the Kubernetes runtime (design
// kubernetes-e5-runtime-enforcement.md, 3.2).  Everything here talks to a
// `device`, which is /dev/rdom on a real system and an in-process emulation in
// the test programs, so one call sequence can run against both and be diffed
// (the conformance suite, tests/rdom-conformance.cpp).
//
// Errors are errno values (0 is success), never exceptions: the callers map
// them to messages that name the sysctl or the class gate behind them.
#pragma once

#include <sys/rdom.h>

#include <array>
#include <cstdint>
#include <memory>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace ocijail::rdom {

// The runtime root domain's key (one per CRI-O instance, design 3.1).
inline constexpr const char* runtime_root_key = "5bsd-cri";

using boot_id = std::array<uint64_t, 2>;

// The kernel interface: the six ioctls of /dev/rdom and close(2) of a domain
// descriptor.  Both return 0 or an errno value.
class device {
   public:
    virtual ~device() = default;
    virtual int ioctl(unsigned long cmd, void* request) = 0;
    virtual int close(int fd) = 0;
};

// /dev/rdom.  On failure returns null and sets *error (ENOENT: the kernel has
// no rdom device).
std::unique_ptr<device> open_real_device(int* error);

// A domain descriptor, closed on destruction.
class handle {
   public:
    handle() = default;
    handle(device* dev, int fd) : dev_(dev), fd_(fd) {}
    handle(const handle&) = delete;
    handle& operator=(const handle&) = delete;
    handle(handle&& o) noexcept : dev_(o.dev_), fd_(o.fd_) { o.fd_ = -1; }
    handle& operator=(handle&& o) noexcept;
    ~handle() { reset(); }
    void reset();
    int fd() const { return fd_; }
    explicit operator bool() const { return fd_ >= 0; }

   private:
    device* dev_{nullptr};
    int fd_{-1};
};

// A C++ view of struct rdom_state.  Memory numbers are bytes; cpu numbers are
// nanoseconds.
struct domain_info {
    boot_id boot{};
    uint64_t id{};
    uint64_t parent_id{};
    uint64_t prisons{};
    uint64_t handles{};
    uint64_t children{};
    uint64_t capabilities{};
    bool retired{};
    uint32_t depth{};
    std::string key;
    uint64_t members{};
    // SIGBUS BUS_OOMERR deliveries to processes of this domain (E4a), counted
    // on the faulting process's own domain and never on its ancestors, whichever
    // limit on the chain refused the page.  mem_oomerr counts the faults on an
    // object owned by a domain that contains the process, mem_oomerr_foreign
    // those on an object another domain owns (a shared object); the kernel counts
    // each delivery in exactly one of the two (kern_rdom.c rdom_mem_oomerr).
    uint64_t mem_oomerr{};
    uint64_t mem_oomerr_foreign{};
    uint64_t mem_limit{};  // RDOM_MEM_UNLIMITED if none
    uint64_t mem_committed{};
    uint64_t mem_reserved{};
    uint64_t mem_failcnt{};
    uint64_t charges{};
    uint64_t cpu_quota{};  // RDOM_CPU_UNLIMITED if none
    uint64_t cpu_period{};
    uint64_t cpu_usage_ns{};
    uint64_t cpu_nr_periods{};
    uint64_t cpu_nr_throttled{};
    uint64_t cpu_throttled_ns{};
    uint64_t cpu_overdraw_max_ns{};
};

domain_info to_info(const rdom_state& st);

// Request builders: every request carries version and size, every reserved
// word zero, the key zero-padded after key_len.  Pure functions, so a unit
// test can check the bytes (design 6.1).  A key of 0 or more than
// RDOM_KEY_MAX bytes is built as given: the kernel is the validator.
rdom_root make_root_request();
rdom_open make_open_request(int parent_fd, const boot_id& boot,
                            std::string_view key, bool create,
                            uint64_t expected_id);
rdom_info make_info_request(int fd);
rdom_next make_next_request(int fd, uint64_t cursor);
rdom_retire make_retire_request(int fd, const boot_id& boot, uint64_t id);
rdom_policy make_policy_request(int fd, uint32_t knob, uint64_t value,
                                uint64_t value2);

// Unit conversion (design 2.2).  Quota and period are microseconds in OCI and
// CRI, nanoseconds in rdom; the conversion is exact multiplication by 1000.
//   quota_us -1: unlimited (*ns = RDOM_CPU_UNLIMITED, no clamp).
//   quota_us 0 or below -1 or below 1000 us: EINVAL (0 is "no change" and is
//   resolved by the caller before it gets here).
//   above RDOM_CPU_QUOTA_MAX ns: clamped to it, *clamped set; never throttles
//   on any real machine.  Multiplication overflow is a clamp too.
int quota_us_to_ns(int64_t quota_us, uint64_t* ns, bool* clamped);
// 1000 .. 1000000 us, else EINVAL.  0 is resolved by the caller.
int period_us_to_ns(uint64_t period_us, uint64_t* ns);

// A key path "a/b/c" is one key per level below the root domain.  Every
// component is 1..RDOM_KEY_MAX bytes without '/' or NUL.  Returns false for a
// malformed path.
bool split_key_path(std::string_view path, std::vector<std::string>* parts);
std::string join_key_path(const std::vector<std::string>& parts);

class client {
   public:
    explicit client(device& dev) : dev_(dev) {}

    // RDOM_ROOT (PRIV_RDOM_CREATE): the root descriptor and the boot id.
    int open_root(handle* root, uint64_t* root_id = nullptr);
    const boot_id& boot() const { return boot_; }

    // RDOM_OPEN.  expected_id != 0 makes the call open-only (ESTALE if the key
    // no longer names that identity).
    int open_key(const handle& parent, std::string_view key, bool create,
                 uint64_t expected_id, handle* out, uint64_t* id = nullptr);
    // Open or create each component below parent.  expected_last, if not 0, is
    // the identity the final component must still name.
    int open_path(const handle& parent, const std::vector<std::string>& parts,
                  bool create, uint64_t expected_last, handle* out,
                  uint64_t* id = nullptr);

    int info(const handle& h, domain_info* out);
    // RDOM_NEXT: the next direct child above *cursor (ENOENT ends).
    int next(const handle& h, uint64_t* cursor, domain_info* out);
    // Every direct child, retired ones included (state tells), in id order.
    int children(const handle& h, std::vector<domain_info>* out);
    int retire(const handle& h, uint64_t id);
    int set_cpu(const handle& h, uint64_t quota_ns, uint64_t period_ns);
    int clear_cpu(const handle& h);
    int set_memory(const handle& h, uint64_t bytes);  // EOPNOTSUPP before E4a
    int clear_memory(const handle& h);

   private:
    device& dev_;
    boot_id boot_{};
    bool have_boot_{false};
};

}  // namespace ocijail::rdom
