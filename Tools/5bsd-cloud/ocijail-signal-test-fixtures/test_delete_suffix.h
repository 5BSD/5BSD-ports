#include <cassert>
extern "C" int __wrap_kill(pid_t,int){assert(false && "delete attempted signal");return -1;}
int main(){using namespace ocijail;char pattern[]="/tmp/ocijail-delete-test-XXXXXX";dir=mkdtemp(pattern);main_app app;
for(auto status:{"created","running","stopped"})for(int identity:{0,1,2,3}){mode=identity;removes=rss=mounts=clears=0;saved={{"status",status},{"pid",-1},{"root_path","/unused"},{"rss_rule","test"},{"config",{{"mounts",nlohmann::json::array()},{"hooks",nlohmann::json::object()}}}};delete_ d(app);d.force_=true;bool failed=false;try{d.run();}catch(...){failed=true;}if(identity<2){assert(!failed);assert(removes==(identity==0));assert(rss==1 && mounts==1 && clears==1);}else{assert(failed && removes==0 && rss==0 && mounts==0 && clears==0);}}
std::filesystem::remove(dir);puts("PASS actual delete::run no signals, absent/mismatch/permission gates, oldpid=-1 cleanup");}
