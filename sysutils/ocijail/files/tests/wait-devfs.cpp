#ifdef NDEBUG
#error assertions required
#endif
#include "ocijail/wait_devfs.h"
#include <signal.h>
#include <unistd.h>
#include <cassert>
static volatile sig_atomic_t signals_seen;
static void handler(int) { signals_seen = 1; }
static void reap(pid_t pid) { int status; pid_t r; do { r=waitpid(pid,&status,0); } while (r<0 && errno==EINTR); assert(r==pid && WIFEXITED(status) && WEXITSTATUS(status)==0); }
int main() {
    struct sigaction sa{}; sa.sa_handler=handler; sigemptyset(&sa.sa_mask); assert(sigaction(SIGUSR1,&sa,nullptr)==0);
    int p[2]; assert(pipe(p)==0);
    pid_t child=fork(); assert(child>=0);
    if(child==0) { close(p[1]); char c; ssize_t n; do { n=read(p[0],&c,1); } while(n<0 && errno==EINTR); _exit(n==1 ? 0 : 2); }
    pid_t trigger=fork(); assert(trigger>=0);
    if(trigger==0) { close(p[0]); for(int i=0;i<20;++i) { kill(getppid(),SIGUSR1); usleep(5000); } char c=1; _exit(write(p[1],&c,1)==1 ? 0 : 3); }
    close(p[0]); close(p[1]);
    bool wait_ok=true;
    try { ocijail::wait_devfs(child); }
    catch (const std::exception&) { wait_ok=false; reap(child); }
    reap(trigger);
    assert(wait_ok && signals_seen);
    child=fork(); assert(child>=0); if(child==0) _exit(9);
    bool failed=false; try { ocijail::wait_devfs(child); } catch(const std::runtime_error&) { failed=true; }
    assert(failed);
    child=fork(); assert(child>=0); if(child==0) { raise(SIGKILL); _exit(5); }
    failed=false; try { ocijail::wait_devfs(child); } catch(const std::runtime_error&) { failed=true; }
    assert(failed);
}
