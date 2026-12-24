#include "ocijail/rdom_client.h"

#include <errno.h>
#include <fcntl.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include <cstring>

namespace ocijail::rdom {

namespace {

class real_device final : public device {
   public:
    explicit real_device(int fd) : fd_(fd) {}
    ~real_device() override { ::close(fd_); }
    int ioctl(unsigned long cmd, void* request) override {
        int r;
        do {
            r = ::ioctl(fd_, cmd, request);
        } while (r < 0 && errno == EINTR);
        return r < 0 ? errno : 0;
    }
    int close(int fd) override { return ::close(fd) < 0 ? errno : 0; }

   private:
    int fd_;
};

}  // namespace

std::unique_ptr<device> open_real_device(int* error) {
    int fd = ::open("/dev/rdom", O_RDWR | O_CLOEXEC);
    if (fd < 0) {
        if (error != nullptr) *error = errno;
        return nullptr;
    }
    return std::make_unique<real_device>(fd);
}

handle& handle::operator=(handle&& o) noexcept {
    if (this != &o) {
        reset();
        dev_ = o.dev_;
        fd_ = o.fd_;
        o.fd_ = -1;
    }
    return *this;
}

void handle::reset() {
    if (fd_ >= 0 && dev_ != nullptr) (void)dev_->close(fd_);
    fd_ = -1;
}

domain_info to_info(const rdom_state& st) {
    domain_info d;
    d.boot = {st.boot[0], st.boot[1]};
    d.id = st.id;
    d.parent_id = st.parent_id;
    d.prisons = st.prisons;
    d.handles = st.handles;
    d.children = st.children;
    d.capabilities = st.capabilities;
    d.retired = st.state == RDOM_STATE_RETIRED;
    d.depth = st.depth;
    d.key.assign(reinterpret_cast<const char*>(st.key),
                 st.key_len > RDOM_KEY_MAX ? RDOM_KEY_MAX : st.key_len);
    d.members = st.members;
    d.mem_oomerr = st.mem_oomerr;
    d.mem_oomerr_foreign = st.mem_oomerr_foreign;
    d.mem_limit = st.mem_limit;
    d.mem_committed = st.mem_committed;
    d.mem_reserved = st.mem_reserved;
    d.mem_failcnt = st.mem_failcnt;
    d.charges = st.charges;
    d.cpu_quota = st.cpu_quota;
    d.cpu_period = st.cpu_period;
    d.cpu_usage_ns = st.cpu_usage_ns;
    d.cpu_nr_periods = st.cpu_nr_periods;
    d.cpu_nr_throttled = st.cpu_nr_throttled;
    d.cpu_throttled_ns = st.cpu_throttled_ns;
    d.cpu_overdraw_max_ns = st.cpu_overdraw_max_ns;
    return d;
}

rdom_root make_root_request() {
    rdom_root r;
    std::memset(&r, 0, sizeof(r));
    r.version = RDOM_VERSION;
    r.size = sizeof(r);
    return r;
}

rdom_open make_open_request(int parent_fd, const boot_id& boot,
                            std::string_view key, bool create,
                            uint64_t expected_id) {
    rdom_open r;
    std::memset(&r, 0, sizeof(r));  // padding after key_len is zero
    r.version = RDOM_VERSION;
    r.size = sizeof(r);
    r.parent_fd = parent_fd;
    r.fd = -1;
    r.flags = create ? RDOM_CREATE : 0;
    r.key_len = static_cast<uint32_t>(key.size());
    r.boot[0] = boot[0];
    r.boot[1] = boot[1];
    r.expected_id = expected_id;
    std::memcpy(r.key, key.data(),
                key.size() > RDOM_KEY_MAX ? RDOM_KEY_MAX : key.size());
    return r;
}

rdom_info make_info_request(int fd) {
    rdom_info r;
    std::memset(&r, 0, sizeof(r));
    r.version = RDOM_VERSION;
    r.size = sizeof(r);
    r.fd = fd;
    return r;
}

rdom_next make_next_request(int fd, uint64_t cursor) {
    rdom_next r;
    std::memset(&r, 0, sizeof(r));
    r.version = RDOM_VERSION;
    r.size = sizeof(r);
    r.fd = fd;
    r.cursor = cursor;
    return r;
}

rdom_retire make_retire_request(int fd, const boot_id& boot, uint64_t id) {
    rdom_retire r;
    std::memset(&r, 0, sizeof(r));
    r.version = RDOM_VERSION;
    r.size = sizeof(r);
    r.fd = fd;
    r.boot[0] = boot[0];
    r.boot[1] = boot[1];
    r.id = id;
    return r;
}

rdom_policy make_policy_request(int fd, uint32_t knob, uint64_t value,
                                uint64_t value2) {
    rdom_policy r;
    std::memset(&r, 0, sizeof(r));
    r.version = RDOM_VERSION;
    r.size = sizeof(r);
    r.fd = fd;
    r.knob = knob;
    r.value = value;
    r.value2 = value2;
    return r;
}

int quota_us_to_ns(int64_t quota_us, uint64_t* ns, bool* clamped) {
    *clamped = false;
    if (quota_us == -1) {
        *ns = RDOM_CPU_UNLIMITED;
        return 0;
    }
    if (quota_us < 1000) return EINVAL;  // 0 is "no change", resolved earlier
    const uint64_t us = static_cast<uint64_t>(quota_us);
    uint64_t v;
    if (__builtin_mul_overflow(us, uint64_t{1000}, &v) ||
        v > RDOM_CPU_QUOTA_MAX) {
        // 549 s of CPU per period exceeds period * ncpus on any real machine
        // (design 2.2): the clamp is recorded by the caller, not silent.
        *ns = RDOM_CPU_QUOTA_MAX;
        *clamped = true;
        return 0;
    }
    *ns = v;
    return 0;
}

int period_us_to_ns(uint64_t period_us, uint64_t* ns) {
    if (period_us < 1000 || period_us > 1000000) return EINVAL;
    *ns = period_us * 1000;
    return 0;
}

bool split_key_path(std::string_view path, std::vector<std::string>* parts) {
    parts->clear();
    if (path.empty()) return false;
    size_t start = 0;
    for (;;) {
        const size_t slash = path.find('/', start);
        const auto part = path.substr(
            start, slash == std::string_view::npos ? slash : slash - start);
        if (part.empty() || part.size() > RDOM_KEY_MAX ||
            part.find('\0') != std::string_view::npos)
            return false;
        parts->emplace_back(part);
        if (slash == std::string_view::npos) break;
        start = slash + 1;
    }
    return true;
}

std::string join_key_path(const std::vector<std::string>& parts) {
    std::string out;
    for (const auto& p : parts) {
        if (!out.empty()) out += '/';
        out += p;
    }
    return out;
}

int client::open_root(handle* root, uint64_t* root_id) {
    rdom_root req = make_root_request();
    int e = dev_.ioctl(RDOM_ROOT, &req);
    if (e != 0) return e;
    boot_ = {req.boot[0], req.boot[1]};
    have_boot_ = true;
    if (root_id != nullptr) *root_id = req.id;
    *root = handle(&dev_, req.fd);
    return 0;
}

int client::open_key(const handle& parent, std::string_view key, bool create,
                     uint64_t expected_id, handle* out, uint64_t* id) {
    if (!have_boot_) return EINVAL;
    rdom_open req =
        make_open_request(parent.fd(), boot_, key, create, expected_id);
    int e = dev_.ioctl(RDOM_OPEN, &req);
    if (e != 0) return e;
    if (id != nullptr) *id = req.id;
    *out = handle(&dev_, req.fd);
    return 0;
}

int client::open_path(const handle& parent,
                      const std::vector<std::string>& parts, bool create,
                      uint64_t expected_last, handle* out, uint64_t* id) {
    if (parts.empty()) return EINVAL;
    handle cur;
    const handle* up = &parent;
    for (size_t i = 0; i < parts.size(); i++) {
        const bool last = i + 1 == parts.size();
        handle next_h;
        // An expected identity is open-only (the kernel refuses it together
        // with create), so it applies to the last component only.
        const uint64_t exp = last ? expected_last : 0;
        int e = open_key(*up, parts[i], create && exp == 0, exp, &next_h,
                         last ? id : nullptr);
        if (e != 0) return e;
        cur = std::move(next_h);
        up = &cur;
    }
    *out = std::move(cur);
    return 0;
}

int client::info(const handle& h, domain_info* out) {
    rdom_info req = make_info_request(h.fd());
    int e = dev_.ioctl(RDOM_INFO, &req);
    if (e != 0) return e;
    *out = to_info(req.state);
    return 0;
}

int client::next(const handle& h, uint64_t* cursor, domain_info* out) {
    rdom_next req = make_next_request(h.fd(), *cursor);
    int e = dev_.ioctl(RDOM_NEXT, &req);
    if (e != 0) return e;
    *cursor = req.cursor;
    *out = to_info(req.state);
    return 0;
}

int client::children(const handle& h, std::vector<domain_info>* out) {
    out->clear();
    uint64_t cursor = 0;
    for (;;) {
        domain_info d;
        int e = next(h, &cursor, &d);
        if (e == ENOENT) return 0;
        if (e != 0) return e;
        out->push_back(std::move(d));
    }
}

int client::retire(const handle& h, uint64_t id) {
    if (!have_boot_) return EINVAL;
    rdom_retire req = make_retire_request(h.fd(), boot_, id);
    return dev_.ioctl(RDOM_RETIRE, &req);
}

int client::set_cpu(const handle& h, uint64_t quota_ns, uint64_t period_ns) {
    rdom_policy req = make_policy_request(h.fd(), RDOM_KNOB_CPU_BANDWIDTH,
                                          quota_ns, period_ns);
    return dev_.ioctl(RDOM_POLICY, &req);
}

int client::clear_cpu(const handle& h) {
    // The kernel wants value2 0 with the unlimited marker, else EINVAL.
    return set_cpu(h, RDOM_CPU_UNLIMITED, 0);
}

int client::set_memory(const handle& h, uint64_t bytes) {
    rdom_policy req =
        make_policy_request(h.fd(), RDOM_KNOB_MEMORY, bytes, 0);
    return dev_.ioctl(RDOM_POLICY, &req);
}

int client::clear_memory(const handle& h) {
    return set_memory(h, RDOM_MEM_UNLIMITED);
}

}  // namespace ocijail::rdom
