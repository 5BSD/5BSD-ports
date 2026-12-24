#include "ocijail/process.h"
#include <sys/resource.h>
#include <sys/wait.h>
#include <libutil.h>
#include <unistd.h>
#include <cstdlib>
#include <limits.h>
#include <signal.h>
#include <time.h>
#include <cerrno>
#include <iostream>
#include <stdexcept>
extern "C" int __wrap_setgroups(int, const gid_t*) { return 0; }
extern "C" int __wrap_setgid(gid_t) { return 0; }
extern "C" int __wrap_setuid(uid_t) { return 0; }
namespace ocijail { void malformed_config(std::string_view s) { throw std::runtime_error(std::string(s)); } }
static volatile sig_atomic_t interrupted = 0;
static void on_signal(int signo) { interrupted = signo; }
static bool install_handlers(void (*handler)(int)) {
    struct sigaction sa{};
    sa.sa_handler = handler;
    sigemptyset(&sa.sa_mask);
    return sigaction(SIGTERM, &sa, nullptr) == 0 &&
        sigaction(SIGINT, &sa, nullptr) == 0 &&
        sigaction(SIGHUP, &sa, nullptr) == 0;
}
// A stuck child must not block the port test indefinitely, even after SIGKILL.
static bool kill_and_reap(pid_t child) {
    if (kill(child, SIGKILL) < 0 && errno != ESRCH) return false;
    struct timespec delay{0, 100000000};
    for (int i = 0; i < 100; ++i) {
        int status = 0;
        pid_t result = waitpid(child, &status, WNOHANG);
        if (result == child) return true;
        if (result < 0 && errno != EINTR) return errno == ECHILD;
        nanosleep(&delay, nullptr);
    }
    return false;
}
int main(int argc, char **argv) {
    if (argc > 1) {
        struct rlimit r{};
        return !isatty(0) || !isatty(1) || !isatty(2) || getrlimit(RLIMIT_NOFILE, &r) || r.rlim_cur != 4 || r.rlim_max != 4;
    }
    int master, slave;
    if (openpty(&master, &slave, nullptr, nullptr, nullptr) != 0 || slave < 3) return 10;
    auto cfg=nlohmann::json::parse(R"({"cwd":"/","args":["placeholder","child"],"rlimits":[{"type":"RLIMIT_NOFILE","soft":4,"hard":4}]})");
    char resolved[PATH_MAX];
    if (!realpath(argv[0], resolved)) return 15;
    cfg["args"][0]=resolved;
    if (!install_handlers(on_signal)) return 18;
    pid_t p=fork();
    if (p < 0) return 11;
    if (p == 0) {
        if (!install_handlers(SIG_DFL) || interrupted) _exit(19);
        close(master);
        try { ocijail::process proc(cfg,std::nullopt,false,0); proc.exec(slave,slave,slave); }
        catch (...) { _exit(12); }
        _exit(13);
    }
    close(slave);
    int status = 0;
    struct timespec started{}, now{}, delay{0, 100000000};
    bool timed_out = clock_gettime(CLOCK_MONOTONIC, &started) != 0;
    int wait_error = 0;
    pid_t waited = 0;
    while (!timed_out && !interrupted) {
        waited = waitpid(p, &status, WNOHANG);
        if (waited == p) break;
        if (waited < 0 && errno != EINTR) { wait_error = errno; break; }
        if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 ||
            now.tv_sec - started.tv_sec >= 60) { timed_out = true; break; }
        nanosleep(&delay, nullptr);
    }
    if (waited != p) {
        // ECHILD means there is no child left to signal; its PID may be reused.
        bool cleaned = wait_error == ECHILD || kill_and_reap(p);
        close(master);
        if (!cleaned) {
            std::cerr << "failed to kill or reap PTY test child within 10 seconds\n";
            return 20;
        }
        if (interrupted) {
            std::cerr << "PTY test interrupted by signal " << interrupted << "\n";
            return 128 + interrupted;
        }
        if (wait_error) {
            std::cerr << "PTY test waitpid failed: " << wait_error << "\n";
            return 21;
        }
        std::cerr << "PTY exec timed out or monotonic clock failed\n";
        return 16;
    }
    close(master);
    if (interrupted) return 128 + interrupted;
    if (!WIFEXITED(status) || WEXITSTATUS(status)!=0) {
        std::cerr << "PTY exec failed: status=" << status << '\n'; return 14;
    }
    std::cout << "PTY low NOFILE exec: PASS\n";
}
