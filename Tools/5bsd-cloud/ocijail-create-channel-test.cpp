#include "ocijail/create_channel.h"
#include <sys/wait.h>
#include <fcntl.h>
#include <cassert>
#include <csignal>
#include <iostream>
#include <stdexcept>
#include <string>

using ocijail::create_channel;
static pid_t failed_fork() { errno = EAGAIN; return -1; }
static void reap(pid_t p) { int s; assert(waitpid(p,&s,0)==p); assert(WIFEXITED(s)&&WEXITSTATUS(s)==0); }
static bool eof(create_channel& c) {
    try { c.receive(); } catch (const std::runtime_error& e) {
        return std::string(e.what()).find("EOF") != std::string::npos;
    }
    return false;
}
static void noop(int) {}
int main(int argc, char** argv) {
    if (argc == 3 && std::string(argv[1]) == "--exec-wait") {
        char token;
        assert(read(std::stoi(argv[2]), &token, 1) == 1);
        _exit(0);
    }
    alarm(15);
    { create_channel c; int fd=c.fd();
      assert(fcntl(fd,F_GETFD)&FD_CLOEXEC);
      try { c.fork_child(failed_fork); assert(false); }
      catch(const std::system_error& e) { assert(e.code().value()==EAGAIN); }
      assert(fcntl(fd,F_GETFD)==-1 && errno==EBADF);
    }
    { create_channel c; auto pid=c.fork_child();
      if (!pid) _exit(0); // before any status write
      assert(eof(c)); reap(pid);
      try { c.send(1); assert(false); }
      catch(const std::system_error& e) { assert(e.code().value()==EPIPE); }
    }
    { create_channel c; auto pid=c.fork_child();
      if (!pid) { assert(c.receive()==1); c.send(0); _exit(0); }
      c.send(1); assert(c.receive()==0); reap(pid);
    }
    { create_channel c; auto pid=c.fork_child();
      if (!pid) { assert(eof(c)); _exit(0); }
      c.close(); reap(pid); // parent failure cannot release hooks
    }
    { create_channel c; auto pid=c.fork_child();
      if (!pid) { assert(c.receive()==1); c.send(1); _exit(0); }
      c.send(1); assert(c.receive()==1); reap(pid); // reported setup failure
    }
    { int release[2]; assert(pipe(release) == 0);
      create_channel c; auto pid=c.fork_child();
      if (!pid) {
          close(release[1]); alarm(30);
          const auto fd = std::to_string(release[0]);
          execl(argv[0], argv[0], "--exec-wait", fd.c_str(), nullptr);
          _exit(91);
      }
      close(release[0]);
      assert(eof(c)); // EOF must occur while the exec'ed peer is still alive.
      int status; assert(waitpid(pid, &status, WNOHANG) == 0);
      assert(write(release[1], "x", 1) == 1); close(release[1]);
      reap(pid);
    }
    // Deliver a real non-restarting signal while receive waits. The test
    // watchdog bounds a defect; no timing ratio is an acceptance assertion.
    { struct sigaction a{}; a.sa_handler=noop; sigemptyset(&a.sa_mask);
      assert(sigaction(SIGUSR1,&a,nullptr)==0);
      create_channel c; auto pid=c.fork_child();
      if (!pid) { for(int i=0;i<1000;i++) kill(getppid(),SIGUSR1); c.send(0); _exit(0); }
      assert(c.receive()==0); reap(pid);
    }
    for (char code : {char(0), char(1)}) {
        create_channel c; auto pid=c.fork_child();
        if (!pid) { alarm(30); c.send(code); for (;;) pause(); }
        assert(c.receive()==code);
        const auto original=pid;
        ocijail::stop_create_child(pid);
        assert(pid==-1);
        int status;
        assert(waitpid(original,&status,WNOHANG)==-1 && errno==ECHILD);
        // This is the cleanup boundary: child already gone, not a guessed wait.
    }
    for (int mode : {0, 1}) {
      struct sigaction inherited{}, old{}, observed{};
      inherited.sa_handler=mode==0 ? SIG_IGN : SIG_DFL;
      inherited.sa_flags=mode==1 ? SA_NOCLDWAIT : 0;
      sigemptyset(&inherited.sa_mask);
      assert(sigaction(SIGCHLD,&inherited,&old)==0);
      {
        create_channel c; auto pid=c.fork_child();
        if (!pid) { alarm(30); c.send(1); for (;;) pause(); }
        assert(sigaction(SIGCHLD,nullptr,&observed)==0);
        assert(observed.sa_handler==SIG_DFL && !(observed.sa_flags&SA_NOCLDWAIT));
        assert(c.receive()==1);
        ocijail::stop_create_child(pid);
      }
      assert(sigaction(SIGCHLD,nullptr,&observed)==0);
      assert(observed.sa_handler==inherited.sa_handler);
      assert((observed.sa_flags&SA_NOCLDWAIT)==(inherited.sa_flags&SA_NOCLDWAIT));
      {
        create_channel c;
        try { c.fork_child(failed_fork); assert(false); }
        catch (const std::system_error& e) { assert(e.code().value()==EAGAIN); }
      }
      assert(sigaction(SIGCHLD,nullptr,&observed)==0);
      assert(observed.sa_handler==inherited.sa_handler);
      assert((observed.sa_flags&SA_NOCLDWAIT)==(inherited.sa_flags&SA_NOCLDWAIT));
      {
        ocijail::waitable_children guard;
        guard.restore(); guard.restore();
        assert(sigaction(SIGCHLD,nullptr,&observed)==0);
        assert(observed.sa_handler==inherited.sa_handler);
      }
      assert(sigaction(SIGCHLD,&old,nullptr)==0);
    }
    std::cout << "11 real socket/fork/EOF/status/CLOEXEC/failure/signal/reap groups PASS\n";
}
