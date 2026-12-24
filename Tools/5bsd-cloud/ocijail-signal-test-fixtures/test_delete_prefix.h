#include <filesystem>
#include <sstream>
#include <optional>
#include <string>
#include <system_error>
#include <iostream>
#include <signal.h>
#include <sys/mount.h>
#include <unistd.h>
#include "nlohmann/json.hpp"
#include "scoped_signal.h"
namespace ocijail {
inline nlohmann::json saved;inline std::filesystem::path dir;inline int mode=0,removes=0,rss=0,mounts=0,clears=0;
struct state_stub {struct lock_stub{};lock_stub lock(){return{};}void load(){}void check_status(){if(saved["pid"]==-1)throw std::runtime_error("invalid PID probe");}bool exists(){return true;}void remove_all(){clears++;}bool contains(const char*k){return saved.contains(k);}auto& operator[](const char*k){return saved[k];}auto get_state_dir(){return dir;}};
struct cli_stub {template<class...T>cli_stub* add_subcommand(T&&...){return this;}template<class...T>cli_stub* add_option(T&&...){return this;}template<class...T>cli_stub* add_flag(T&&...){return this;}cli_stub* required(){return this;}template<class T>void final_callback(T){}};
struct main_app:cli_stub {state_stub get_runtime_state(const std::string&){return{};}};
struct delete_ {static void init(main_app&);delete_(main_app&);void run();main_app& app_;std::string id_;bool force_{};};
struct jail {void remove(){removes++;}};
inline jail checked_container_jail(state_stub&,const std::string&){if(mode==1)throw std::system_error(ENOENT,std::system_category());if(mode==2)throw std::runtime_error("mismatch");if(mode==3)throw std::system_error(EPERM,std::system_category());return{};}
inline void remove_rss_rule(const std::string&){rss++;}
template<class...T>void unmount_volumes(T&&...){mounts++;}
inline void require_unmounted_tree(std::filesystem::path,bool){}
struct hook {template<class...T>static void run_hooks(T&&...){}};
}
