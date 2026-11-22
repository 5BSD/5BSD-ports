import argparse,pathlib,subprocess,tempfile,unittest
p=argparse.ArgumentParser();p.add_argument('--source',type=pathlib.Path,required=True);p.add_argument('--json-include',type=pathlib.Path,required=True);args,rest=p.parse_known_args()
def part(file,start,end):
 s=(args.source/'ocijail'/file).read_text();a=s.index(start);return s[a:s.index(end,a)]
PRE=r'''
#include <sys/param.h>
#include <sys/sysctl.h>
#include <sys/user.h>
#include <cerrno>
#include <limits>
#include <system_error>
#include <iostream>
#include <nlohmann/json.hpp>
using json=nlohmann::json;
std::string fault;int queries=0,jail_queries=0,saves=0;
struct jail {
 int id;int jid() const{return id;}
 static jail find(int id){return {id};}
 template<class T>T get(const std::string& key) {
  if(id!=8||key!="name")throw std::runtime_error("bad membership lookup");
  if(fault=="descgone"||fault=="descperm")throw std::system_error(fault=="descgone"?ENOENT:EPERM,std::system_category());
  if(fault=="descendant")return "test.child";
  if(fault=="parentdescendant")return "parent.test.child";
  if(fault=="prefixcollision")return "test-other.child";
  return "sibling";
 }
 static jail find(const std::string& name) {
  ++jail_queries;
  if(name!=((fault=="parent"||fault=="parentdescendant")?"parent.test":"test")) throw std::runtime_error("wrong jail name");
  if(fault=="jailmissing"||fault=="jailperm") throw std::system_error(fault=="jailmissing"?ENOENT:EPERM,std::system_category());
  return {fault=="jailwrong"?8:7};
 }
};
int status_sysctl(const int* mib,unsigned n,void* out,size_t* size,const void*,size_t) {
 ++queries;
 if(n!=4||mib[0]!=CTL_KERN||mib[1]!=KERN_PROC||mib[2]!=KERN_PROC_PID||mib[3]!=123) throw std::runtime_error("bad query");
 if(fault=="missing"||fault=="permission"||fault=="interrupted") {errno=fault=="missing"?ESRCH:fault=="permission"?EPERM:EINTR;return -1;}
 if(fault=="empty") {*size=0;return 0;}
 auto* k=static_cast<kinfo_proc*>(out);k->ki_pid=fault=="wrongpid"?124:123;k->ki_jid=fault=="hostpid"?0:(fault=="descendant"||fault=="parentdescendant"||fault=="prefixcollision"||fault=="sibling"||fault=="descgone"||fault=="descperm")?8:7;k->ki_stat=(fault=="zombie"||fault=="savefailure")?SZOMB:SRUN;
 if(fault=="short") --*size;
 return 0;
}
struct runtime_state {
 json state_{{"pid",123},{"jid",7},{"status","running"}}; std::string_view id_="test";
 auto& operator[](const char* k){return state_[k];} bool contains(const char* k){return state_.contains(k);}
 void check_status();void save(){++saves;if(fault=="savefailure") throw std::system_error(ENOSPC,std::system_category());}
};
'''
POST=r'''
void require(bool b,const char* m){if(!b)throw std::runtime_error(m);}
int main(int argc,char** argv) {
 try {
 require(argc==2,"args");fault=argv[1];runtime_state s;
 bool malformed=false;
 if(fault=="zero") {s.state_["pid"]=0;malformed=true;}
 if(fault=="negative") {s.state_["pid"]=-1;malformed=true;}
 if(fault=="overflow") {s.state_["pid"]=UINT64_MAX;malformed=true;}
 if(fault=="string") {s.state_["pid"]="123";malformed=true;}
 if(fault=="nopid") {s.state_.erase("pid");malformed=true;}
 if(fault=="nojid") {s.state_.erase("jid");malformed=true;}
 if(fault=="badjid") {s.state_["jid"]=0;malformed=true;}
 if(fault=="parent"||fault=="parentdescendant") s.state_["parent_jail"]="parent";
 if(fault=="stopped") {s.state_["status"]="stopped";s.state_["pid"]=-1;}
 if(fault=="created") s.state_["status"]="created";
 const auto before=s.state_;bool failed=false;int error=0;
 try{s.check_status();}catch(const std::system_error& e){failed=true;error=e.code().value();}catch(const std::exception&){failed=true;}
 bool stop=fault=="jailmissing"||fault=="missing"||fault=="empty"||fault=="zombie"||fault=="hostpid"||fault=="sibling"||fault=="prefixcollision"||fault=="descgone";
 bool expected=fault=="savefailure"||malformed||fault=="jailwrong"||fault=="wrongpid"||fault=="descperm"||fault=="short"||fault=="jailperm"||fault=="permission"||fault=="interrupted";
 require(failed==expected,"wrong outcome");require(saves==((stop||fault=="savefailure")?1:0),"wrong persistence count");
 if(stop||fault=="savefailure") require(s.state_["status"]=="stopped","not stopped");else require(s.state_==before,"state changed");
 if(malformed||fault=="stopped") require(queries==0&&jail_queries==0,"invalid PID inspected");
 if(fault=="jailmissing"||fault=="jailwrong"||fault=="jailperm")require(queries==0,"queried after invalid jail");
 if(fault=="permission"||fault=="jailperm"||fault=="descperm")require(error==EPERM,"wrong permission error");
 if(fault=="savefailure")require(error==ENOSPC,"save error swallowed");
 if(fault=="interrupted")require(error==EINTR,"wrong interrupt error");
 std::cout<<"PASS "<<fault<<"\n";return 0;
 }catch(const std::exception& e){std::cerr<<e.what()<<"\n";return 1;}
}
'''
class Status(unittest.TestCase):
 def test_boundaries(self):
  helper=part('scoped_signal.h','template<class Value>','inline int parse_container_signal')
  helper+=part('scoped_jail.h','template<class State>','inline void check_attached_jid')
  body=part('main.cpp','void runtime_state::check_status() {','main_app::main_app')
  with tempfile.TemporaryDirectory(prefix='ocijail-status-') as d:
   d=pathlib.Path(d);(d/'test.cpp').write_text(PRE+helper+'\n#define sysctl status_sysctl\n'+body+POST)
   subprocess.run(['nice','-n','20','/usr/bin/clang++','-std=c++20','-Wall','-Wextra','-Werror','-isystem',str(args.json_include),str(d/'test.cpp'),'-o',str(d/'test')],check=True)
   for case in ['running','created','parent','stopped','zero','negative','overflow','string','nopid','nojid','badjid','jailmissing','jailwrong','jailperm','missing','empty','zombie','wrongpid','hostpid','short','permission','interrupted','descendant','parentdescendant','prefixcollision','sibling','descgone','descperm','savefailure']:
    with self.subTest(case=case):subprocess.run([str(d/'test'),case],check=True,timeout=30)
if __name__=='__main__':unittest.main(argv=[__file__]+rest)
