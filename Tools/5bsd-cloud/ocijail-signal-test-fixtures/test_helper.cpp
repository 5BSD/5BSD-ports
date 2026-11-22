#include "scoped_signal.h"
#include <cassert>
#include <sys/mman.h>
#include <cstdio>
using namespace ocijail;
int main() {
 for (auto name:{"TERM","term","SIGTERM","sigterm"}) assert(parse_container_signal(name)==SIGTERM);
 assert(parse_container_signal("KILL")==SIGKILL);
 assert(parse_container_signal("0")==0);
 for(auto name:{"-1","99999999999999999","999","15x","","SIG"}) {
  bool failed=false;try { (void)parse_container_signal(name); }catch(...) {failed=true;} assert(failed);
 }
 for(int mode:{0,1}) {
  struct sigaction action{},old{},after{};action.sa_handler=mode ? SIG_DFL : SIG_IGN;action.sa_flags=mode ? SA_NOCLDWAIT : 0;sigemptyset(&action.sa_mask);
  assert(sigaction(SIGCHLD,&action,&old)==0);run_scoped_signal(-1,[]{});
  assert(sigaction(SIGCHLD,nullptr,&after)==0);assert(after.sa_handler==action.sa_handler && (after.sa_flags&SA_NOCLDWAIT)==(action.sa_flags&SA_NOCLDWAIT));assert(sigaction(SIGCHLD,&old,nullptr)==0);
 }
 int fd=open("/dev/null",O_RDONLY);
 run_scoped_signal(fd,[&] {assert(fcntl(fd,F_GETFD)==-1 && errno==EBADF);});
 assert(fcntl(fd,F_GETFD)>=0);close(fd);
 bool failed=false;
 try {run_scoped_signal(-1,[]{throw std::system_error(EPERM,std::system_category());});}
 catch(const std::system_error& e){failed=e.code().value()==EPERM;} assert(failed);
 failed=false;try {run_scoped_signal(-1,[]{_exit(0);});}catch(...){failed=true;}assert(failed);
 failed=false;try {run_scoped_signal(-1,[]{_exit(2);});}catch(...){failed=true;}assert(failed);
 failed=false;try {run_scoped_signal(-1,[]{throw std::runtime_error("scope");});}catch(...){failed=true;}assert(failed);
 puts("PASS real fork/IPC, inherited descriptor close, error/short-report, parser");
}
