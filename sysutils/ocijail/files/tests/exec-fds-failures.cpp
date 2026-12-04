#include <fcntl.h>
#include <unistd.h>
#include <cerrno>
#include <cstdarg>
#include <cstdio>
#include <stdexcept>
#include <system_error>
static int fail_op;
static int inject_fcntl(int fd,int cmd,...){
 int arg=0;if(cmd==F_SETFD){va_list ap;va_start(ap,cmd);arg=va_arg(ap,int);va_end(ap);}
 if((fail_op==1 && cmd==F_GETFD)||(fail_op==2 && cmd==F_SETFD)){errno=EIO;return -1;}
 return cmd==F_SETFD ? ::fcntl(fd,cmd,arg) : ::fcntl(fd,cmd);
}
static int inject_close_range(unsigned int first,unsigned int last,int flags){
 if(fail_op==3){errno=EIO;return -1;}return ::close_range(first,last,flags);
}
#define fcntl inject_fcntl
#define close_range inject_close_range
#include "ocijail/exec_fds.h"
#undef fcntl
#undef close_range
int main(){
 for(int op=1;op<=3;op++){
  if(op==2 && ::fcntl(0,F_SETFD,FD_CLOEXEC)<0)return 2;
  fail_op=op;bool failed=false;
  try{if(op==3)ocijail::checked_close_range(100);else ocijail::prepare_stdio(0,1,2);}catch(const std::system_error& e){failed=e.code().value()==EIO;}
  fail_op=0;if(op==2 && ::fcntl(0,F_SETFD,0)<0)return 3;
  if(!failed)return 10+op;
 }
 puts("injected descriptor failures: PASS");return 0;
}
