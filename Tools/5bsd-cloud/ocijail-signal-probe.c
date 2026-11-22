/* Guest-only fixture. Never run on the development host.
 * CHECK uses a FIFO happens-before edge after ocijail kill has returned.
 * SIGUSR1 is blocked; sigtimedwait(0) observes pending delivery without sleeps.
 */
#ifdef __linux__
typedef unsigned long size_t;
#define ABI "linux"
#define USER_SIGNAL 10
/* GNU ABI tag selects Linux even for a static ELF without PT_INTERP. */
__asm__(".pushsection .note.ABI-tag,\"a\",@note\n.balign 4\n.long 4,16,1\n.asciz \"GNU\"\n.long 0,3,2,0\n.popsection\n");
#define RDWR 2
#define WRITE_CREATE_TRUNC (1|64|512)
static long sc(long n,long a,long b,long c,long d,long e,long f) {
 register long r10 __asm__("r10")=d,r8 __asm__("r8")=e,r9 __asm__("r9")=f;
 long out;
 __asm__ volatile("syscall":"=a"(out):"a"(n),"D"(a),"S"(b),"d"(c),"r"(r10),"r"(r8),"r"(r9):"rcx","r11","memory","cc");
 return out;
}
static long rd(int f,void*p,size_t n){return sc(0,f,(long)p,n,0,0,0);}
static long wr(int f,const void*p,size_t n){return sc(1,f,(long)p,n,0,0,0);}
static int op(const char*p,int flags){return (int)sc(257,-100,(long)p,flags,0600,0,0);}
static void cl(int f){(void)sc(3,f,0,0,0,0,0);}
static long pid(void){return sc(39,0,0,0,0,0,0);}
static long child(void){return sc(57,0,0,0,0,0,0);}
static int ren(const char*a,const char*b){return (int)sc(82,(long)a,(long)b,0,0,0,0);}
__attribute__((noreturn)) static void die(int code){sc(231,code,0,0,0,0,0);__builtin_unreachable();}
static int block_signal(void){unsigned long mask=1UL<<(USER_SIGNAL-1);return (int)sc(14,0,(long)&mask,0,8,0,0);}
static int pending(void){unsigned long mask=1UL<<(USER_SIGNAL-1);long timeout[2]={0,0};long r=sc(128,(long)&mask,0,(long)timeout,8,0,0);return r==USER_SIGNAL?1:r==-11?0:-1;}
#else
#include <sys/types.h>
#include <unistd.h>
#include <fcntl.h>
#include <signal.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#define ABI "freebsd"
#define RDWR O_RDWR
#define WRITE_CREATE_TRUNC (O_WRONLY|O_CREAT|O_TRUNC)
#define rd read
#define wr write
#define pid getpid
#define child fork
#define ren rename
#define cl close
#define die _exit
static int op(const char*p,int flags){return open(p,flags,0600);}
static int block_signal(void){sigset_t set;sigemptyset(&set);sigaddset(&set,SIGUSR1);return sigprocmask(SIG_BLOCK,&set,0);}
static int pending(void){sigset_t set;struct timespec zero={0,0};sigemptyset(&set);sigaddset(&set,SIGUSR1);int n=sigtimedwait(&set,0,&zero);return n==SIGUSR1?1:n<0&&errno==EAGAIN?0:-1;}
#endif
static size_t length(const char*s){size_t n=0;while(s[n])++n;return n;}
static int same(const char*a,const char*b){while(*a&&*a==*b){++a;++b;}return *a==*b;}
static void add(char*out,size_t*at,const char*s){while(*s){if(*at>=1000)die(20);out[(*at)++]=*s++;}out[*at]=0;}
static void number(char*out,size_t*at,unsigned long n){char b[32];size_t k=0;do{b[k++]=(char)('0'+n%10);n/=10;}while(n);while(k){if(*at>=1000)die(20);out[(*at)++]=b[--k];}out[*at]=0;}
static void path(char*out,const char*dir,const char*role,const char*ext){size_t at=0;add(out,&at,dir);add(out,&at,"/");add(out,&at,role);add(out,&at,ext);}
static void publish(const char*dir,const char*role,const char*ext,const char*text){
 char p[1024],tmp[1024];path(p,dir,role,ext);path(tmp,dir,role,".tmp");
 int f=op(tmp,WRITE_CREATE_TRUNC);if(f<0)die(21);size_t n=length(text),at=0;
 while(at<n){long r=wr(f,text+at,n-at);if(r<=0)die(22);at+=(size_t)r;}cl(f);if(ren(tmp,p)<0)die(23);
}
static void serve(const char*dir,const char*role){
 char p[1024],line[1024];path(p,dir,role,".in");int f=op(p,RDWR);if(f<0)die(24);
 size_t at=0;number(line,&at,(unsigned long)pid());add(line,&at," " ABI "\n");publish(dir,role,".ready",line);
 for(;;){char token[80];size_t n=0;for(;;){char c;long r=rd(f,&c,1);if(r!=1)die(25);if(c=='\n')break;if(n>=sizeof(token)-1)die(26);if(!((c>='a'&&c<='z')||(c>='0'&&c<='9')))die(27);token[n++]=c;}token[n]=0;if(!n)die(28);
  int count=0;for(;;){int r=pending();if(r<0)die(29);if(!r)break;++count;}
  at=0;add(line,&at,token);add(line,&at," ");number(line,&at,(unsigned long)pid());add(line,&at," ");number(line,&at,(unsigned long)count);add(line,&at," " ABI "\n");publish(dir,role,".reply",line);
  if(same(token,"quit")){cl(f);die(0);}
 }
}
static int probe_main(int argc,char**argv){
 if(argc!=3||block_signal()<0)return 2;
 if(same(argv[1],"tree")){for(int i=0;i<2;++i){long p=child();if(p<0)return 3;if(!p)serve(argv[2],i?"c2":"c1");}serve(argv[2],"init");}
 else if(same(argv[1],"solo"))serve(argv[2],"init");
 return 2;
}
#ifdef __linux__
__attribute__((noreturn,used)) void linux_start(unsigned long*stack){die(probe_main((int)stack[0],(char**)(stack+1)));}
__asm__(".global _start\n_start:\nmov %rsp,%rdi\nand $-16,%rsp\ncall linux_start\n");
#else
int main(int argc,char**argv){return probe_main(argc,argv);}
#endif
