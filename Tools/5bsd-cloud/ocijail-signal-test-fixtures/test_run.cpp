#include "ocijail/main.h"
#define private public
#include "kill.h"
#undef private
#include <sys/mman.h>
#include <cassert>
#include <signal.h>
#include <cstdio>
namespace ocijail {nlohmann::json saved;int* effects;}
extern "C" int __wrap_kill(pid_t pid,int sig){auto e=ocijail::effects;assert(e[0]==1 && e[1]==1);e[2]=pid;e[3]=sig;e[6]++;if(e[7]){errno=e[7];return -1;}return 0;}
int main(){using namespace ocijail;effects=(int*)mmap(nullptr,4096,PROT_READ|PROT_WRITE,MAP_SHARED|MAP_ANON,-1,0);assert(effects!=MAP_FAILED);main_app app;
 auto reset=[] {for(int i=0;i<8;++i)effects[i]=0;saved={{"status","running"},{"pid",123}};};
 reset();{ocijail::kill k(app);k.run();assert(effects[2]==123 && effects[3]==SIGTERM && effects[6]==1);}
 reset();{ocijail::kill k(app);k.all_=true;k.signame_="0";k.run();assert(effects[2]==-1 && effects[3]==0 && effects[6]==1);}
 reset();{ocijail::kill k(app);k.pid_=456;k.signame_="SIGKILL";k.run();assert(effects[2]==456 && effects[3]==SIGKILL);}
 for(int pid:{-1,0}){reset();saved["pid"]=pid;ocijail::kill k(app);bool fail=false;try{k.run();}catch(...){fail=true;}assert(fail && effects[6]==0 && effects[0]==0);}
 for(int pid:{-1,0}){reset();ocijail::kill k(app);k.pid_=pid;bool fail=false;try{k.run();}catch(...){fail=true;}assert(fail && effects[6]==0);}
 for(auto value:{nlohmann::json(uint64_t(4294967419)),nlohmann::json("123"),nlohmann::json(1.5)}){reset();saved["pid"]=value;ocijail::kill k(app);bool fail=false;try{k.run();}catch(...){fail=true;}assert(fail && effects[6]==0);}
 reset();saved["status"]="stopped";{ocijail::kill k(app);k.run();assert(effects[6]==0);}
 for(int field:{4,5}){reset();effects[field]=1;ocijail::kill k(app);bool fail=false;try{k.run();}catch(...){fail=true;}assert(fail && effects[6]==0);}
 reset();effects[7]=ESRCH;{ocijail::kill k(app);k.run();assert(effects[6]==1);}
 reset();effects[7]=EPERM;{ocijail::kill k(app);bool failed=false;try{k.run();}catch(...){failed=true;}assert(failed && effects[6]==1);}
 puts("PASS actual kill::run with stub state/jail and wrapped kill; no signals sent");}
