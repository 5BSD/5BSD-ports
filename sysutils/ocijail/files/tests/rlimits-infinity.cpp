#define setrlimit test_setrlimit
#define getrlimit test_getrlimit
#include "ocijail/rlimits.h"
#include <cassert>
#include <cstdlib>
#include <iostream>
#include <limits>
#undef assert
#define assert(x) do { if (!(x)) { std::cerr << "failed: " #x << "\n"; std::abort(); } } while (0)
static struct rlimit applied{};
extern "C" int test_setrlimit(int, const struct rlimit *r) { applied=*r; return 0; }
extern "C" int test_getrlimit(int, struct rlimit *r) { *r=applied; return 0; }
int main() {
    using namespace ocijail;
    using nlohmann::json;
    auto j=json::parse(R"({"rlimits":[{"type":"RLIMIT_CORE","soft":9223372036854775807,"hard":9223372036854775807}]})");
    auto limits=parse_rlimits(j);
    assert(limits.size()==1 && limits[0].value.rlim_cur==RLIM_INFINITY && limits[0].value.rlim_max==RLIM_INFINITY);
    apply_rlimits(limits);
    assert(applied.rlim_cur==RLIM_INFINITY && applied.rlim_max==RLIM_INFINITY);
    j["rlimits"][0]["soft"]=5;
    limits=parse_rlimits(j);
    assert(limits[0].value.rlim_cur==5 && limits[0].value.rlim_max==RLIM_INFINITY);
    j["rlimits"][0]["soft"]=static_cast<uint64_t>(RLIM_INFINITY);
    j["rlimits"][0]["hard"]=5;
    bool rejected=false; try { parse_rlimits(j); } catch (const std::invalid_argument&) { rejected=true; }
    assert(rejected);
    j["rlimits"][0]["soft"]=0;
    j["rlimits"][0]["hard"]=static_cast<uint64_t>(RLIM_INFINITY)+1;
    rejected=false; try { parse_rlimits(j); } catch (const std::invalid_argument&) { rejected=true; }
    assert(rejected);
    j["rlimits"][0]["hard"]=std::numeric_limits<uint64_t>::max();
    rejected=false; try { parse_rlimits(j); } catch (const std::invalid_argument&) { rejected=true; }
    assert(rejected); // Linux all-ones requires an ABI decision the runtime lacks.
}
