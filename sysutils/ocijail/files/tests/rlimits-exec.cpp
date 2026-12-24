#include "ocijail/process.h"
#include "ocijail/process_exec_watch.h"
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
#include <cstdlib>
#include <iostream>
#include <string>
extern "C" int __wrap_setgroups(int, const gid_t*) { return 0; }
extern "C" int __wrap_setgid(gid_t) { return 0; }
extern "C" int __wrap_setuid(uid_t) { return 0; }
namespace ocijail { void malformed_config(std::string_view s) { throw std::runtime_error(std::string(s)); } }
static void require(bool x) { if (!x) { std::cerr << "process exec rlimit test failed\n"; std::exit(1); } }
int main(int argc, char **argv) {
    if (argc > 1) { struct rlimit r{}; return getrlimit(RLIMIT_NOFILE, &r) != 0 || r.rlim_cur != 32 || r.rlim_max != 32; }
    auto cfg=nlohmann::json::parse(R"({"cwd":"/","args":["placeholder","child"],"rlimits":[{"type":"RLIMIT_NOFILE","soft":32,"hard":32}]})");
    cfg["args"][0]=argv[0];
    auto run=[&](bool clamped, bool badcwd) {
        auto request=cfg;
        if (badcwd) request["cwd"]="/ocijail-rlimit-test-nonexistent";
        if (clamped) request["rlimits"]=nlohmann::json::parse(R"([{"type":"RLIMIT_NPROC","soft":0,"hard":0}])");
        int gate[2]; require(pipe(gate)==0);
        pid_t child=fork(); require(child>=0);
        if (child==0) {
            close(gate[1]); char token;
            if (read(gate[0], &token, 1)!=1) _exit(4);
            close(gate[0]);
            try { ocijail::process proc(request,std::nullopt,false,0); proc.exec(0,1,2); }
            catch (const std::exception& e) {
                const bool expected=clamped && std::string(e.what())=="kernel changed requested process.rlimits value";
                _exit(expected ? 0 : 2);
            }
            _exit(3);
        }
        close(gate[0]);
        ocijail::process_exec_watch watch(child);
        require(write(gate[1], "x", 1)==1); close(gate[1]);
        bool exec_observed=true;
        try { watch.wait(); } catch (const std::exception& e) {
            require(std::string(e.what())=="container exited before exec");
            exec_observed=false;
        }
        require(exec_observed==!clamped);
        int status; require(waitpid(child,&status,0)==child && WIFEXITED(status) && WEXITSTATUS(status)==(badcwd ? 2 : 0));
    };
    run(false, false); run(true, false); run(true, true);
}
