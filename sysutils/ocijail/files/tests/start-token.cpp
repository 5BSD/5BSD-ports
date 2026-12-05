#include <cassert>
#include <cerrno>
#include <fcntl.h>
#include <stdexcept>
#include <system_error>
#include <signal.h>
#include <sys/wait.h>
#include <unistd.h>
static int interrupted_reads;
static ssize_t tracked_read(int fd, void *buf, size_t size) {
    ssize_t n = ::read(fd, buf, size);
    if (n < 0 && errno == EINTR) ++interrupted_reads;
    return n;
}
#define read tracked_read
#include "ocijail/start_token.h"
#undef read

static volatile sig_atomic_t interrupted;
static void on_signal(int) { interrupted = 1; }

int main() {
    for (int mode = 0; mode < 3; ++mode) {
        int fds[2]; assert(pipe(fds) == 0);
        if (mode != 2) { char token = mode == 0 ? 0 : 1; assert(write(fds[1], &token, 1) == 1); }
        close(fds[1]);
        bool rejected = false;
        try { ocijail::wait_start_token(fds[0]); } catch (const std::runtime_error&) { rejected = true; }
        assert(rejected == (mode != 0));
        errno = 0; assert(fcntl(fds[0], F_GETFD) == -1 && errno == EBADF);
    }
    bool failed = false;
    try { ocijail::wait_start_token(-1); } catch (const std::system_error& e) { failed = e.code().value() == EBADF; }
    assert(failed);

    struct sigaction action{}, previous{};
    action.sa_handler = on_signal;
    sigemptyset(&action.sa_mask);
    assert(sigaction(SIGUSR1, &action, &previous) == 0);
    int fds[2]; assert(pipe(fds) == 0);
    pid_t child = fork(); assert(child >= 0);
    if (child == 0) {
        close(fds[0]);
        usleep(100000);
        if (kill(getppid(), SIGUSR1) != 0) _exit(1);
        usleep(100000);
        char token = 0;
        if (write(fds[1], &token, 1) != 1) _exit(1);
        close(fds[1]); _exit(0);
    }
    close(fds[1]);
    ocijail::wait_start_token(fds[0]);
    int status; assert(waitpid(child, &status, 0) == child);
    assert(WIFEXITED(status) && WEXITSTATUS(status) == 0 && interrupted == 1 && interrupted_reads > 0);
    assert(sigaction(SIGUSR1, &previous, nullptr) == 0);
}
