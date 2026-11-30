#include <sys/param.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <fcntl.h>
#include <signal.h>
#include <unistd.h>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <iostream>
#include "nlohmann/json.hpp"
#include "ocijail/scoped_signal.h"
#include "ocijail/process_exec_watch.h"
using namespace ocijail;
using nlohmann::json;
namespace fs = std::filesystem;
std::string scenario;
fs::path root;
pid_t init_pid;
int reads = 0;
void event(const std::string& s) { std::ofstream(root/"events",std::ios::app)<<s<<'\n'; }
extern "C" int __real_sysctl(const int*,u_int,void*,size_t*,const void*,size_t);
extern "C" int __wrap_sysctl(const int* m,u_int n,void* out,size_t* size,const void* in,size_t len) {
 int r=__real_sysctl(m,n,out,size,in,len);
 if(r==0 && *size==sizeof(kinfo_proc)) {
  auto* p=static_cast<kinfo_proc*>(out);p->ki_jid=scenario=="wrong-prison"?43:42;
  if(scenario=="changed-process" && ++reads==2)p->ki_start.tv_usec++;
 }
 return r;
}
struct Lock {~Lock(){}};
struct State {
 json data;
 State():data{{"status","created"},{"pid",init_pid},{"config",{{"hooks",json::object()}}}}{}
 Lock lock(){return{};}void load(){}
 json& operator[](const char* k){return data[k];}
 fs::path get_state_dir(){return root;}
 void save(){event("save="+data["status"].get<std::string>());}
};
struct App{State get_runtime_state(const std::string&){return{};}};
struct Jail{int jid(){return 42;}};
Jail checked_container_jail(State&,const std::string&){if(scenario=="wrong-jail")throw std::runtime_error("named jail mismatch");return{};}
struct hook{static void run_hooks(App&,json&,const char*,State&){event("poststart");}};
struct Start{App app_;std::string id_="fixture";void run();};
