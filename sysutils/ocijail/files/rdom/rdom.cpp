#include <sys/types.h>
#include <sys/ioctl.h>
#include <sys/sysctl.h>
#include <fcntl.h>
#include <sha256.h>
#include <algorithm>
#include <cerrno>
#include <stdexcept>
#include <system_error>

#include "ocijail/rdom.h"

namespace ocijail::rdom {

[[noreturn]] static void throw_error(const char* what) {
    throw std::system_error{errno, std::system_category(), what};
}

template <typename T>
static T make_request() {
    T req{};
    req.version = RDOM_VERSION;
    req.size = sizeof(req);
    return req;
}

uint64_t kernel_features() {
    uint64_t features;
    size_t len = sizeof(features);
    if (::sysctlbyname("kern.rdom.features", &features, &len, nullptr, 0) < 0) {
        return 0;
    }
    return features;
}

std::string make_key(const std::string& name) {
    if (name.size() <= RDOM_KEY_MAX) {
        return name;
    }
    char digest[SHA256_DIGEST_STRING_LENGTH];
    static_assert(sizeof(digest) - 1 <= RDOM_KEY_MAX);
    return ::SHA256_Data(name.data(), name.size(), digest);
}

std::optional<tree> tree::open() {
    tree t;
    t.device_.reset(::open("/dev/rdom", O_RDWR | O_CLOEXEC));
    if (!t.device_) {
        if (errno == ENOENT) {
            return std::nullopt;
        }
        throw_error("opening /dev/rdom");
    }
    auto req = make_request<rdom_root>();
    if (::ioctl(t.device_.get(), RDOM_ROOT, &req) < 0) {
        if (errno == EPERM) {
            return std::nullopt;
        }
        throw_error("opening the root resource domain");
    }
    t.root_ = {unique_fd{req.fd}, req.id};
    std::copy(req.boot, req.boot + 2, t.boot_);
    return t;
}

std::optional<domain> tree::do_open(const domain& parent,
                                    std::string_view key,
                                    uint64_t id,
                                    bool create) const {
    auto req = make_request<rdom_open>();
    if (key.empty() || key.size() > sizeof(req.key)) {
        throw std::runtime_error("bad key for a resource domain");
    }
    req.parent_fd = parent.fd.get();
    req.fd = -1;
    req.flags = create ? RDOM_CREATE : 0;
    req.key_len = key.size();
    std::copy(key.begin(), key.end(), req.key);
    std::copy(boot_, boot_ + 2, req.boot);
    req.expected_id = id;
    if (::ioctl(device_.get(), RDOM_OPEN, &req) < 0) {
        // EINVAL is for an id which has not been used since the last boot
        if (!create && (errno == ENOENT || errno == ESTALE ||
                        (id != 0 && errno == EINVAL))) {
            return std::nullopt;
        }
        throw_error("opening a resource domain");
    }
    return domain{unique_fd{req.fd}, req.id};
}

std::optional<domain> tree::open(const domain& parent,
                                 std::string_view key,
                                 uint64_t id) const {
    return do_open(parent, key, id, false);
}

std::optional<domain> tree::open(const std::vector<std::string>& keys,
                                 uint64_t id) const {
    std::optional<domain> d;
    for (std::size_t i = 0; i < keys.size(); i++) {
        bool last = i == keys.size() - 1;
        d = open(d ? *d : root_, keys[i], last ? id : 0);
        if (!d) {
            break;
        }
    }
    return d;
}

domain tree::create(const domain& parent, std::string_view key) const {
    return std::move(*do_open(parent, key, 0, true));
}

rdom_state tree::get_state(const domain& d) const {
    auto req = make_request<rdom_info>();
    req.fd = d.fd.get();
    if (::ioctl(device_.get(), RDOM_INFO, &req) < 0) {
        throw_error("reading the state of a resource domain");
    }
    return req.state;
}

std::vector<rdom_state> tree::get_children(const domain& d) const {
    std::vector<rdom_state> res;
    uint64_t cursor = 0;
    for (;;) {
        auto req = make_request<rdom_next>();
        req.fd = d.fd.get();
        req.cursor = cursor;
        if (::ioctl(device_.get(), RDOM_NEXT, &req) < 0) {
            if (errno == ENOENT) {
                return res;
            }
            throw_error("listing resource domains");
        }
        cursor = req.cursor;
        if (req.state.state == RDOM_STATE_ALIVE) {
            res.push_back(req.state);
        }
    }
}

void tree::retire(const domain& d) const {
    auto req = make_request<rdom_retire>();
    req.fd = d.fd.get();
    std::copy(boot_, boot_ + 2, req.boot);
    req.id = d.id;
    if (::ioctl(device_.get(), RDOM_RETIRE, &req) < 0 && errno != ESTALE) {
        throw_error("retiring a resource domain");
    }
}

void tree::set_policy(const domain& d,
                      uint32_t knob,
                      uint64_t value,
                      uint64_t value2) const {
    auto req = make_request<rdom_policy>();
    req.fd = d.fd.get();
    req.knob = knob;
    req.value = value;
    req.value2 = value2;
    if (::ioctl(device_.get(), RDOM_POLICY, &req) < 0) {
        throw_error("setting a limit of a resource domain");
    }
}

void tree::set_cpu(const domain& d, uint64_t quota, uint64_t period) const {
    set_policy(d, RDOM_KNOB_CPU_BANDWIDTH, quota, period);
}

void tree::set_memory(const domain& d, uint64_t limit) const {
    set_policy(d, RDOM_KNOB_MEMORY, limit, 0);
}

}  // namespace ocijail::rdom
