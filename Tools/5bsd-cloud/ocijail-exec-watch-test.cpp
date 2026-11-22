#include "ocijail/process_exec_watch.h"
#include "ocijail/waitable_children.h"
#include <sys/wait.h>
#include <signal.h>
#include <cassert>
#include <iostream>
using namespace ocijail;
static void run(bool execute, bool collect_exit_first) {
    waitable_children guard;
    int release[2];
    assert(pipe(release) == 0);
    pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        alarm(15);
        close(release[1]);
        char token;
        if (read(release[0], &token, 1) != 1) _exit(55);
        close(release[0]);
        if (execute) execl("/usr/bin/true", "custom-zero", nullptr);
        else execl("/nonexistent-ocijail-exec-fixture", "missing", nullptr);
        _exit(127);
    }
    close(release[0]);
    process_exec_watch watch(pid);
    assert(write(release[1], "x", 1) == 1);
    close(release[1]);
    int status;
    if (collect_exit_first) assert(waitpid(pid, &status, 0) == pid);
    bool success = false;
    try { watch.wait(); success = true; }
    catch (const std::runtime_error& e) {
        assert(std::string(e.what()) == "container exited before exec");
    }
    assert(success == execute);
    if (!collect_exit_first) assert(waitpid(pid, &status, 0) == pid);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == (execute ? 0 : 127));
    guard.restore();
}
int main() {
    alarm(30);
    for (bool exec : {false, true})
        for (bool exited : {false, true}) run(exec, exited);
    for (pid_t pid : {0, -1}) {
        try { process_exec_watch watch(pid); assert(false); }
        catch (const std::runtime_error&) {}
    }
    // Registration after a child's exit cannot invent a past EXEC event.
    waitable_children guard;
    pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) _exit(0);
    siginfo_t info{};
    assert(waitid(P_PID, pid, &info, WEXITED | WNOWAIT) == 0);
    process_exec_watch watch(pid);
    try { watch.wait(); assert(false); }
    catch (const std::runtime_error& e) {
        assert(std::string(e.what()) == "container exited before exec");
    }
    int status;
    assert(waitpid(pid, &status, 0) == pid);
    std::cout << "7 real process-watch groups PASS\n";
}
