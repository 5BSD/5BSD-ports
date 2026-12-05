#include "ocijail/rlimits.h"
#include <sys/wait.h>
#include <unistd.h>
#include <cstdlib>
#include <iostream>
#undef assert
#define assert(x) do { if (!(x)) { std::cerr << "failed: " #x << "\n"; std::abort(); } } while (0)
using nlohmann::json;
int main(int argc, char** argv) {
    if (argc > 1) { struct rlimit r; return getrlimit(RLIMIT_NOFILE, &r) || r.rlim_cur != 32 || r.rlim_max != 32; }
    using namespace ocijail;
    assert(parse_rlimits(json::object()).empty());
    for (const char* s : {R"({"rlimits":{}})", R"({"rlimits":[{"type":"RLIMIT_AS","soft":1,"hard":1},{"type":"RLIMIT_VMEM","soft":1,"hard":1}]})", R"({"rlimits":[{"type":"RLIMIT_NOFILE","soft":9223372036854775807,"hard":18446744073709551615}]})", R"({"rlimits":[{"type":"RLIMIT_NOFILE","soft":1,"hard":9223372036854775807}]})", R"({"rlimits":[{"type":"RLIMIT_NOFILE","soft":5,"hard":4}]})", R"({"rlimits":[{"type":"RLIMIT_NOFILE","soft":-1,"hard":4}]})", R"({"rlimits":[{"type":"RLIMIT_RTTIME","soft":1,"hard":1}]})", R"({"rlimits":[{"type":"RLIMIT_NOFILE","soft":5,"hard":5},{"type":"RLIMIT_NOFILE","soft":5,"hard":5}]})"}) {
        bool rejected=false; try { parse_rlimits(json::parse(s)); } catch (const std::exception&) { rejected=true; } assert(rejected);
    }
    bool failed=false; try { apply_rlimits({{-1, {1, 1}}}); } catch (const std::system_error&) { failed=true; } assert(failed);
    pid_t clamp=fork(); assert(clamp>=0); if(!clamp) { try { apply_rlimits({{RLIMIT_NPROC, {0, 0}}}); _exit(1); } catch (const std::exception& e) { _exit(std::string(e.what()) == "kernel changed requested process.rlimits value" ? 0 : 2); } } int clampstatus; assert(waitpid(clamp,&clampstatus,0)==clamp && WIFEXITED(clampstatus) && WEXITSTATUS(clampstatus)==0);
    auto rss=parse_rlimits(json::parse(R"({"rlimits":[{"type":"RLIMIT_RSS","soft":32,"hard":32}]})")); assert(rss.size()==1 && rss[0].resource==RLIMIT_RSS);
    auto limits=parse_rlimits(json::parse(R"({"rlimits":[{"type":"RLIMIT_NOFILE","soft":32,"hard":32}]})"));
    struct rlimit before; assert(getrlimit(RLIMIT_NOFILE,&before)==0);
    pid_t p=fork(); assert(p>=0);
    if (!p) { apply_rlimits(limits); struct rlimit actual; if(getrlimit(RLIMIT_NOFILE,&actual) || actual.rlim_cur!=32 || actual.rlim_max!=32) _exit(1); execl(argv[0], "test", "verify", nullptr); _exit(2); }
    int status; assert(waitpid(p,&status,0)==p && WIFEXITED(status) && WEXITSTATUS(status)==0);
    struct rlimit after; assert(getrlimit(RLIMIT_NOFILE,&after)==0 && after.rlim_cur==before.rlim_cur && after.rlim_max==before.rlim_max);
}
