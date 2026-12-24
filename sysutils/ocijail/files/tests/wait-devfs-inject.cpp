#ifdef NDEBUG
#error assertions required
#endif
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include <cerrno>
#include <cassert>
static int calls, inject;
pid_t intercepted_waitpid(pid_t pid, int *status, int options);
#define waitpid intercepted_waitpid
#include "ocijail/wait_devfs.h"
#undef waitpid
pid_t intercepted_waitpid(pid_t pid, int *status, int options) {
    ++calls;
    if (inject != 0) { errno=inject; inject=0; return -1; }
    return ::waitpid(pid,status,options);
}
int main() {
    pid_t child=fork(); assert(child>=0); if (child==0) _exit(0);
    inject=EINTR; ocijail::wait_devfs(child); assert(calls==2);
    calls=0; inject=ECHILD; bool seen=false;
    try { ocijail::wait_devfs(getpid()); }
    catch(const std::system_error& e) { seen=e.code().value()==ECHILD; }
    assert(seen && calls==1);
}
