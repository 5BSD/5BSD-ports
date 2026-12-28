#pragma once

#include <sys/rdom.h>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include "ocijail/fd.h"

namespace ocijail::rdom {

// A resource domain, see rdom(4). The id belongs to this one only: another
// domain which gets the same key later has a different id.
struct domain {
    unique_fd fd;
    uint64_t id;
};

// Has all RDOM_CAP_* which the kernel supports, or zero.
uint64_t kernel_features();

// A key for any name. This is the name itself if it is short enough.
std::string make_key(const std::string& name);

inline std::string_view get_key(const rdom_state& st) {
    return {reinterpret_cast<const char*>(st.key), st.key_len};
}

// The kernel's domains. All errors which are not mentioned are thrown as
// std::system_error.
class tree {
   public:
    // Returns nothing if there are no domains here: the kernel is too old or
    // we are in a jail.
    static std::optional<tree> open();

    const domain& root() const { return root_; }

    // Returns nothing if there is no such domain (any more).
    std::optional<domain> open(const domain& parent,
                               std::string_view key,
                               uint64_t id = 0) const;
    std::optional<domain> open(const std::vector<std::string>& keys,
                               uint64_t id = 0) const;

    // Create a domain, or open it if it exists.
    domain create(const domain& parent, std::string_view key) const;

    rdom_state get_state(const domain& d) const;

    // Without those which are retired
    std::vector<rdom_state> get_children(const domain& d) const;

    // Nobody can enter the domain or find it after this. It ceases to exist
    // when there is nothing left in it.
    void retire(const domain& d) const;

    // In nanoseconds, or RDOM_CPU_UNLIMITED and 0
    void set_cpu(const domain& d, uint64_t quota, uint64_t period) const;

    // In bytes, or RDOM_MEM_UNLIMITED
    void set_memory(const domain& d, uint64_t limit) const;

   private:
    std::optional<domain> do_open(const domain& parent,
                                  std::string_view key,
                                  uint64_t id,
                                  bool create) const;
    void set_policy(const domain& d,
                    uint32_t knob,
                    uint64_t value,
                    uint64_t value2) const;

    unique_fd device_;
    domain root_{unique_fd{}, 0};
    uint64_t boot_[2];
};

}  // namespace ocijail::rdom
