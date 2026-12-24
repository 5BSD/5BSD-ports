#include <fcntl.h>
#include <unistd.h>
#include <sys/wait.h>
#include <climits>
#include <cstdio>
#include <cstring>
#include <stdexcept>
#include <system_error>
#include "ocijail/exec_fds.h"
static void require(bool b,const char* msg){if(!b)throw std::runtime_error(msg);}
int main(int argc,char** argv){try{
 if(argc==2 && !strcmp(argv[1],"inspect")) {
   for(int i=0;i<3;i++) if(fcntl(i,F_GETFD)<0) return 10+i;
   return 0;
 }
 if(argc==2 && !strcmp(argv[1],"preserve")) {
   int a=fcntl(19,F_GETFD); int ae=errno; int b=fcntl(20,F_GETFD); int c=fcntl(21,F_GETFD); int ce=errno;
   return a<0 && ae==EBADF && b>=0 && c<0 && ce==EBADF ? 0 : 21;
 }
 if(argc==2 && !strcmp(argv[1],"closed")) {
   return fcntl(0,F_GETFD)==-1 && errno==EBADF && fcntl(1,F_GETFD)>=0 && fcntl(2,F_GETFD)>=0 ? 0 : 20;
 }
 require(ocijail::first_cloexec_fd(0)==3,"zero");
 require(ocijail::first_cloexec_fd(INT_MAX-3)==INT_MAX,"maximum");
 for(int n : {-1,INT_MAX-2,INT_MAX}) {bool bad=false;try{(void)ocijail::first_cloexec_fd(n);}catch(const std::runtime_error&){bad=true;}require(bad,"invalid count");}
 bool bad=false;try{ocijail::checked_dup2(-1,50);}catch(const std::system_error& e){bad=e.code().value()==EBADF;}require(bad,"invalid dup");
 bad=false;try{ocijail::prepare_stdio(0,0,1);}catch(const std::runtime_error&){bad=true;}require(bad,"invalid mapping");
 int fd=open("/dev/null",O_RDONLY);require(fd>=0,"open");ocijail::checked_dup2(fd,100);close(fd);
 ocijail::checked_dup2(100,99);ocijail::checked_close_range(100);require((fcntl(99,F_GETFD)&FD_CLOEXEC)==0,"preserved boundary");int flags100=fcntl(100,F_GETFD);require(flags100>=0 && (flags100&FD_CLOEXEC)!=0,"close range flags");close(99);close(100);ocijail::checked_close_range(INT_MAX);
 for(int mode=0;mode<6;mode++){
  pid_t p=fork();require(p>=0,"fork");if(p==0){
   alarm(20);
   if(mode==5){int f=open("/dev/null",O_RDONLY);if(f<0)_exit(35);for(int i=19;i<=21;i++)if(dup2(f,i)<0)_exit(36);if(f!=19&&f!=20&&f!=21)close(f);if(fcntl(19,F_SETFD,FD_CLOEXEC)<0)_exit(37);try{ocijail::checked_close_range(ocijail::first_cloexec_fd(18));}catch(...){_exit(38);}execl(argv[0],argv[0],"preserve",(char*)nullptr);_exit(39);}
   if(mode<3){int f=open("/dev/null",O_RDWR);if(f<0||dup2(f,mode)<0)_exit(30);if(f!=mode)close(f);if(fcntl(mode,F_SETFD,FD_CLOEXEC)<0)_exit(31);}
   else if(mode==3){for(int i=0;i<3;i++)if(fcntl(i,F_SETFD,FD_CLOEXEC)<0)_exit(32);}
   else close(0);
   try{if(mode<3)ocijail::prepare_stdio(mode,mode,mode);else ocijail::prepare_stdio(0,1,2);ocijail::checked_close_range(3);}catch(...){_exit(33);}
   execl(argv[0],argv[0],mode==4?"closed":"inspect",(char*)nullptr);_exit(34);
  }
  int status=0;require(waitpid(p,&status,0)==p&&WIFEXITED(status)&&WEXITSTATUS(status)==0,"post-exec stdio");
 }
 puts("descriptor syscall and exec checks: PASS");return 0;
 }catch(const std::exception& e){fprintf(stderr,"%s\n",e.what());return 1;}}
