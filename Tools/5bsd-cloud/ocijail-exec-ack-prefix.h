#include <sys/file.h>
#include <sys/socket.h>
#include <unistd.h>
#include <fstream>
#include <sstream>
#include <filesystem>
#include <optional>
#include <iostream>
#include "nlohmann/json.hpp"
#include "ocijail/create_channel.h"
#include "ocijail/process_exec_watch.h"
#include "ocijail/scoped_signal.h"
namespace fs=std::filesystem;
using nlohmann::json;
using namespace ocijail;
std::string scenario;
bool did_pre_start=false;
fs::path event_path;
void event(const std::string& v){std::ofstream f(event_path,std::ios::app);f<<v<<'\n';f.close();}
extern "C" pid_t __real_fork();
extern "C" pid_t __wrap_fork(){if(scenario=="fork-fail"){errno=EAGAIN;return -1;}return __real_fork();}
enum class test_mode {VALIDATION,NORMAL};
struct Lock{int fd_=-1;Lock(){fd_=open((event_path.string()+".lock").c_str(),O_RDWR|O_CREAT,0600);if(fd_<0||flock(fd_,LOCK_EX)<0)throw std::runtime_error("lock");}Lock(const Lock&)=delete;~Lock(){if(fd_>=0)::close(fd_);}void close(){event("lock-close");::close(fd_);fd_=-1;}};
struct State{json data={{"status","running"},{"pid",12}};Lock lock(){return{};}void load(){if(scenario=="bad-pid")data["pid"]=-1;if(scenario=="created")data["status"]="created";}
 void check_status(){event("check-status");if(scenario=="stopped")data["status"]="stopped";}
 json& operator[](const char*k){return data[k];}};
struct App{test_mode get_test_mode(){return test_mode::NORMAL;}State get_runtime_state(const std::string&){return{};}std::ostream& log(){return std::cerr;}};
struct Jail{int jid(){return 42;}void attach(){event("attach");if(scenario=="attach-fail")throw std::runtime_error("attach");}};
Jail checked_container_jail(State&,const std::string&){event("checked-jail");if(scenario=="mismatch" || (scenario=="foreground-replaced" && did_pre_start))throw std::runtime_error("mismatch");return{};}
void check_attached_jid(int n){event("attached-jid="+std::to_string(n));if(scenario=="attached-mismatch")throw std::runtime_error("wrong jid");}
struct process{template<class...T>process(T&&...){}std::tuple<int,int,int>pre_start(){did_pre_start=true;event("pre-start");if(scenario=="pre-fail")throw std::runtime_error("pre");if(scenario=="child-exit")::_exit(12);return{0,1,2};}void validate(){event("validate");if(scenario=="validate-fail")throw std::runtime_error("validate");}void exec(int,int,int){event("exec");if(scenario=="exec-fail"){execl("/nonexistent-exec-fixture","missing",nullptr);::_exit(127);}execl("/usr/bin/true","true",nullptr);::_exit(126);}};
struct Exec{App app_;std::string id_="test";fs::path process_;std::optional<fs::path>console_socket_,pid_file_;std::optional<bool>tty_;bool detach_=true;int preserve_fds_=0;void run();};
