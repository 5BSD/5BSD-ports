from pathlib import Path
import subprocess
import tempfile
import argparse
ap = argparse.ArgumentParser(description='Compile actual create-channel and extracted setup rollback tests; no jail operations')
ap.add_argument('--source', type=Path, required=True, help='normal fully patched ocijail WRKSRC')
ap.add_argument('--cxx', default='c++')
args = ap.parse_args()
r = args.source.resolve()
source=(r/'ocijail/create.cpp').read_text()
body=source[source.index('    bool poststop_on_failure = false;'):source.index('    auto& j = *owned_jail;')]
body=body.replace('channel.fork_child()', 'channel.fork_child(failed_fork)').replace('::unmount(', 'fake_unmount(')
prefix=r'''
#include "ocijail/create_channel.h"
#include <sys/stat.h>
#include <sys/mount.h>
#include <cassert>
#include <filesystem>
#include <optional>
#include <sstream>
#include <vector>
using namespace ocijail;
namespace fs=std::filesystem;
std::vector<std::string> calls;
int failure=0;
pid_t failed_fork(){calls.push_back("fork");errno=EAGAIN;return -1;}
struct field {template<class T> void operator=(const T&){};};
struct State {field operator[](const char*){return {};};fs::path dir;
 auto get_state_dir(){return dir;} void save(){calls.push_back("save");}
 void remove_all(){calls.push_back("state_remove");}};
struct jail {static jail find(const std::string&){return {};}
 template<class T>T get(const char*){return 0;}
 template<class T>void set(const char*,T){}
 static jail create(int){calls.push_back("jail_create");if(failure==1)throw std::runtime_error("create");return {};}
 int jid(){return 42;}void remove(){calls.push_back("jail_remove");if(failure==2)throw std::runtime_error("remove");}};
struct App{std::ostringstream out;auto& log(){return out;}};
struct Mounts{bool is_array(){return true;}};
struct hook {static void run_hooks(App&,int,const char*,State&){calls.push_back("poststop");}};
void unmount_volumes(App&,State&,const fs::path&,Mounts&){calls.push_back("unmount_volumes");}
void require_unmounted_tree(const fs::path&,bool){calls.push_back("check_tree");}
int fake_unmount(const char*,int){calls.push_back("unmount_root");return 0;}
void run(const fs::path& dir){
 State state;state.dir=dir;App app_;Mounts config_mounts;int config_hooks=0;
 fs::path root_path=dir;bool root_readonly=true;
 std::optional<std::string> parent_jail;std::string memory_rule;int jconf=0;
 create_channel channel;
'''
post=r'''
 (void)pid;
}
int main(int argc,char**argv){
 assert(argc==2);fs::path p=argv[1];fs::create_directory(p);
 for(int mode=0;mode<4;mode++){
   failure=mode;calls.clear();fs::remove(p/"start_wait");
   if(mode==3){std::ofstream f(p/"start_wait");}
   try{run(p);assert(false);}catch(const std::exception&){}
   if(mode==0)assert((calls==std::vector<std::string>{"jail_create","save","fork","jail_remove","unmount_volumes","check_tree","unmount_root","state_remove"}));
   if(mode==1)assert((calls==std::vector<std::string>{"jail_create","unmount_volumes","check_tree","unmount_root","state_remove"}));
   if(mode==2)assert((calls==std::vector<std::string>{"jail_create","save","fork","jail_remove"}));
   if(mode==3)assert((calls==std::vector<std::string>{"jail_create","save","jail_remove","unmount_volumes","check_tree","unmount_root","state_remove"}));
 }
 fs::remove_all(p);
}
'''
with tempfile.TemporaryDirectory(prefix='ocijail-setup-') as tmp:
 p=Path(tmp);(p/'test.cpp').write_text('#include <fstream>\n'+prefix+body+post)
 subprocess.run(['nice','-n','20',args.cxx,'-std=c++20','-Wall','-Wextra','-Werror','-I'+str(r),str(p/'test.cpp'),'-o',str(p/'test')],check=True,timeout=120)
 subprocess.run([str(p/'test'),str(p/'state')],check=True,timeout=15)
 channel = Path(__file__).resolve().with_name('ocijail-create-channel-test.cpp')
 subprocess.run(['nice','-n','20',args.cxx,'-std=c++20','-Wall','-Wextra','-Werror',
                 '-I'+str(r),str(channel),'-o',str(p/'channel')],check=True,timeout=120)
 subprocess.run([str(p/'channel')],check=True,timeout=20)
print('4 actual pre-fork create setup rollback groups PASS (jail/mount edges stubbed)')
