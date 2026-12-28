// How limits are set, with a kernel that has memory limits and can be made to
// refuse them. This takes the place of rdom.cpp.
#include <cstdlib>
#include <iostream>

#include "ocijail/resources_rdom.cpp"

using namespace ocijail;

static rdom_state kernel;
static int spurious;   // refuse this often without a reason
static bool stubborn;  // say yes and do nothing

namespace ocijail::rdom {

rdom_state tree::get_state(const domain&) const { return kernel; }

void tree::set_cpu(const domain&, uint64_t quota, uint64_t period) const {
    if (!stubborn) {
        kernel.cpu_quota = quota;
        kernel.cpu_period = period;
    }
}

void tree::set_memory(const domain&, uint64_t limit) const {
    if (spurious > 0 ||
        (limit < kernel.mem_limit &&
         limit < kernel.mem_committed + kernel.mem_reserved)) {
        spurious--;
        throw std::system_error{EBUSY, std::system_category()};
    }
    if (!stubborn) {
        kernel.mem_limit = limit;
    }
}

}  // namespace ocijail::rdom

static void check(bool ok, const char* what) {
    if (!ok) {
        std::cerr << "FAIL: " << what << "\n";
        std::exit(1);
    }
}

static bool set(const json& resources) {
    // There is no way to make one, and none of its members is used
    alignas(rdom::tree) static char tree[sizeof(rdom::tree)];
    try {
        set_limits(reinterpret_cast<rdom::tree&>(tree),
                   rdom::domain{unique_fd{}, 1},
                   get_limits(parse_resources(resources)));
        return true;
    } catch (const std::exception& e) {
        std::cout << "  " << e.what() << "\n";
        return false;
    }
}

int main() {
    kernel.cpu_quota = RDOM_CPU_UNLIMITED;
    kernel.mem_limit = RDOM_MEM_UNLIMITED;
    kernel.mem_committed = 5000;
    kernel.mem_reserved = 500;

    check(set({{"cpu", {{"quota", 20000}}}}), "quota");
    check(kernel.cpu_quota == 20000000 && kernel.cpu_period == 100000000,
          "quota in nanoseconds");
    check(set({{"cpu", {{"quota", INT64_MAX}, {"period", 1000}}}}), "large quota");
    check(kernel.cpu_quota == RDOM_CPU_QUOTA_MAX, "largest quota");
    check(!set({{"cpu", {{"quota", 20000}, {"period", INT64_MAX}}}}),
          "large period");
    check(set({}), "no limits");
    check(kernel.cpu_quota == RDOM_CPU_UNLIMITED && kernel.cpu_period == 0,
          "quota was removed");

    check(set({{"memory", {{"limit", 10000}}}}), "memory");
    check(kernel.mem_limit == 10000, "memory limit");
    check(!set({{"memory", {{"limit", 5499}}}}), "less than is in use");
    check(kernel.mem_limit == 10000, "memory limit stays");
    spurious = 1000;
    check(set({{"memory", {{"limit", 5500}}}}), "refused without a reason");
    check(kernel.mem_limit == 5500, "memory limit of what is in use");
    check(set({{"memory", {{"limit", -1}}}}), "no memory limit");
    check(kernel.mem_limit == RDOM_MEM_UNLIMITED, "memory limit was removed");

    stubborn = true;
    check(!set({{"cpu", {{"quota", 20000}}}}), "quota has no effect");
    check(!set({{"memory", {{"limit", 10000}}}}), "memory limit has no effect");
    std::cout << "PASS\n";
}
