#include <cerrno>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdexcept>
#include <sys/stat.h>
#include <sys/wait.h>
#include <chrono>
#include <unistd.h>
#include "ocijail/start_fifo.h"

static volatile sig_atomic_t test_interrupted;
static void interrupted(int) { test_interrupted = 1; }
static void require(bool ok, const char* what) { if (!ok) throw std::runtime_error(what); }
struct owned_child {
 pid_t pid;
 ~owned_child() {
  if (pid <= 0) return;
  int status; pid_t r;
  do { r=waitpid(pid,&status,WNOHANG); } while(r<0 && errno==EINTR);
  if(r==0) {
   kill(pid,SIGKILL);
   do { r=waitpid(pid,&status,0); } while(r<0 && errno==EINTR);
  }
 }
};
static int wait_readable(int fd, int milliseconds) {
 auto end=std::chrono::steady_clock::now()+std::chrono::milliseconds(milliseconds);
 for (;;) {
  if(test_interrupted) throw std::runtime_error("FIFO test interrupted");
  auto remaining=std::chrono::duration_cast<std::chrono::milliseconds>(end-std::chrono::steady_clock::now()).count();
  if(remaining<=0) return 0;
  pollfd p{fd,POLLIN,0}; int r=poll(&p,1,static_cast<int>(remaining));
  if(r<0 && errno==EINTR) continue;
  if(r<0) throw std::runtime_error("FIFO test poll failed");
  if(r==0) return 0;
  if(p.revents & POLLIN) return 1;
  throw std::runtime_error("FIFO test channel closed");
 }
}
static void read_byte(int fd, char expected) {
 char c; ssize_t n;
 do { n=read(fd,&c,1); } while(n<0 && errno==EINTR && !test_interrupted);
 require(n==1 && c==expected,"unexpected FIFO test channel byte");
}
// Reader and writer use a real FIFO. The child also has an independent alarm
// so it cannot remain indefinitely if the test parent is killed.
static void test_reader_writer(const char* path) {
 int ready[2],result[2]; require(pipe(ready)==0,"ready pipe");require(pipe(result)==0,"result pipe");
 struct sigaction action{},oldint{},oldterm{},oldpipe{};
 action.sa_handler=interrupted;sigemptyset(&action.sa_mask);
 require(sigaction(SIGINT,&action,&oldint)==0,"SIGINT setup");
 require(sigaction(SIGTERM,&action,&oldterm)==0,"SIGTERM setup");
 action.sa_handler=SIG_IGN;require(sigaction(SIGPIPE,&action,&oldpipe)==0,"SIGPIPE setup");
 pid_t pid=fork();require(pid>=0,"fork");
 if(pid==0) {
  alarm(15);close(ready[0]);close(result[0]);
  try {
   int fd=ocijail::open_start_fifo(path);char token;
   if(write(ready[1],"R",1)!=1)_exit(1);
   ssize_t n;do{n=read(fd,&token,1);}while(n<0 && errno==EINTR);
   close(fd);if(n!=1 || token!=0 || write(result[1],"S",1)!=1)_exit(1);
   _exit(0);
  }catch(...){_exit(1);}
 }
 owned_child child{pid};close(ready[1]);close(result[1]);
 require(wait_readable(ready[0],10000)==1,"reader did not become ready");read_byte(ready[0],'R');
 require(wait_readable(result[0],200)==0,"reader returned before writer release");
 int writer=open(path,O_WRONLY|O_NONBLOCK|O_CLOEXEC);require(writer>=0,"open FIFO writer");
 char token=0;ssize_t n;do{n=write(writer,&token,1);}while(n<0 && errno==EINTR && !test_interrupted);close(writer);require(n==1,"write FIFO release");
 require(wait_readable(result[0],10000)==1,"reader did not receive release");read_byte(result[0],'S');
 int status;pid_t r;do{r=waitpid(pid,&status,0);}while(r<0 && errno==EINTR && !test_interrupted);
 require(r==pid && WIFEXITED(status) && WEXITSTATUS(status)==0,"reader failed");child.pid=-1;
 close(ready[0]);close(result[0]);
 require(sigaction(SIGINT,&oldint,nullptr)==0,"SIGINT restore");
 require(sigaction(SIGTERM,&oldterm,nullptr)==0,"SIGTERM restore");
 require(sigaction(SIGPIPE,&oldpipe,nullptr)==0,"SIGPIPE restore");
}
int main() {
 char dir[] = "/tmp/ocijail-start-fifo-XXXXXX";
 char fifo[128], regular[128], link[128];
 bool made = false;
 try {
  require(mkdtemp(dir) != nullptr, "mkdtemp");
  made = true;
  require(snprintf(fifo,sizeof(fifo),"%s/fifo",dir)>0, "fifo path");
  require(snprintf(regular,sizeof(regular),"%s/file",dir)>0, "file path");
  require(snprintf(link,sizeof(link),"%s/link",dir)>0, "link path");
  require(mkfifo(fifo,0600)==0,"mkfifo");
  int fd=ocijail::open_start_fifo(fifo);
  require(fd>=0,"open FIFO");
  int fdflags=fcntl(fd,F_GETFD);
  require(fdflags>=0 && (fdflags&FD_CLOEXEC),"FIFO CLOEXEC");
  int flags=fcntl(fd,F_GETFL);
  require(flags>=0 && !(flags&O_NONBLOCK),"FIFO blocking mode");
  require(close(fd)==0,"close FIFO");
  test_reader_writer(fifo);
  fd=open(regular,O_CREAT|O_WRONLY|O_EXCL,0600);
  require(fd>=0,"create regular file");
  require(close(fd)==0,"close regular file");
  bool rejected=false;
  try { fd=ocijail::open_start_fifo(regular);close(fd); } catch(const std::runtime_error&) { rejected=true; }
  require(rejected,"regular file rejected");
  rejected=false;
  try { fd=ocijail::open_start_fifo("/dev/null");close(fd); } catch(const std::runtime_error&) { rejected=true; }
  require(rejected,"device rejected");
  require(symlink(fifo,link)==0,"create symlink");
  rejected=false;
  try { fd=ocijail::open_start_fifo(link);close(fd); } catch(const std::system_error&) { rejected=true; }
  require(rejected,"symlink rejected");
  require(unlink(link)==0,"remove symlink");
  require(unlink(regular)==0,"remove regular file");
  require(unlink(fifo)==0,"remove FIFO");
  require(rmdir(dir)==0,"remove directory");
  return 0;
 } catch(const std::exception& e) {
  std::fprintf(stderr,"FIFO test: %s\n",e.what());
  // Only paths under our own newly-created directory are cleaned up.
  if(made) {
   std::snprintf(fifo,sizeof(fifo),"%s/fifo",dir);
   std::snprintf(regular,sizeof(regular),"%s/file",dir);
   std::snprintf(link,sizeof(link),"%s/link",dir);
   (void)unlink(link); (void)unlink(regular); (void)unlink(fifo); (void)rmdir(dir);
  }
  return 1;
 }
}
