#!/usr/bin/env python3
"""Compile actual ocijail lifecycle/update bodies with bounded local test fixtures.
No jail/sysctl/VM operation. --source is a normal fully patched ocijail source tree.
Lifecycle uses real filesystem/flock/fork; update replaces state/jail/syscall edges.
"""
import argparse
import pathlib
import subprocess
import tempfile

PREFIX = "#include <cassert>\n#include <type_traits>\n\n#include <sys/file.h>\n#include <sys/stat.h>\n#include <sys/wait.h>\n#include <fcntl.h>\n#include <unistd.h>\n#include <filesystem>\n#include <system_error>\n#include <stdexcept>\n#include <iostream>\nnamespace fs=std::filesystem;\nbool notify_root=false; int notify_fd=-1;\nint observed_flock(int fd,int op){if(notify_fd>=0&&op==LOCK_EX){struct stat st; fstat(fd,&st); if(st.st_ino!=0){char c='x';if(write(notify_fd,&c,1)!=1)_exit(90);close(notify_fd);notify_fd=-1;}}return ::flock(fd,op);}\nint observed_root_flock(int fd,int op){return notify_root?observed_flock(fd,op) : ::flock(fd,op);}\n"
POST = '\nvoid req(bool b){if(!b)throw std::runtime_error("test failed");}\nint main(int argc,char**argv){\n if(argc!=2)return 2;fs::path root=argv[1];fs::create_directories(root);\n runtime_state a(root/"a");\n {auto first=a.create();bool denied=false;try{auto duplicate=a.create();}catch(...){denied=true;}req(denied&&fs::exists(a.state_lock_));}\n {auto l=a.lock();req(l.fd_>=0);}\n int p[2];req(pipe(p)==0);auto old=a.lock();pid_t child=fork();req(child>=0);\n if(!child){close(p[0]);close(old.fd_);old.fd_=-1;notify_fd=p[1];try{auto got=a.lock();_exit(2);}catch(...){_exit(0);}}\n close(p[1]);char c;req(read(p[0],&c,1)==1);close(p[0]);\n // Child has opened the old lock. It signals immediately before flock.\n // A different container must remain usable while that child waits.\n runtime_state b(root/"b");{auto independent=b.create();req(fs::exists(b.state_lock_));}\n fs::remove_all(a.state_dir_);auto successor=a.create();old.close();\n int status;req(waitpid(child,&status,0)==child&&WIFEXITED(status)&&WEXITSTATUS(status)==0);\n req(fs::exists(a.state_lock_));successor.close();\n // Incomplete directories remain safely deletable through a current lock.\n runtime_state incomplete(root/"incomplete");fs::create_directory(incomplete.state_dir_);\n {auto l=incomplete.lock();fs::remove_all(incomplete.state_dir_);}req(!fs::exists(incomplete.state_dir_));\n {auto retry=incomplete.create();req(fs::exists(incomplete.state_lock_));}\n // Simulate the protected mkdir/open publication region with the actual\n // initialization guard; waiter announces reaching that guard via a pipe.\n runtime_state pending(root/"pending");int init_pipe[2];req(pipe(init_pipe)==0);\n int pending_fd;pid_t waiter;\n {\n  state_init_lock publishing(root);fs::create_directory(pending.state_dir_);\n  waiter=fork();req(waiter>=0);\n  if(!waiter){close(publishing.fd);publishing.fd=-1;close(init_pipe[0]);notify_root=true;notify_fd=init_pipe[1];try{auto got=pending.lock();_exit(0);}catch(...){_exit(3);}}\n  close(init_pipe[1]);char ready;req(read(init_pipe[0],&ready,1)==1);close(init_pipe[0]);\n  req(!fs::exists(pending.state_lock_));\n  pending_fd=open(pending.state_lock_.c_str(),O_CREAT|O_EXCL|O_RDWR|O_EXLOCK,0600);req(pending_fd>=0);\n }\n close(pending_fd);req(waitpid(waiter,&status,0)==waiter&&WIFEXITED(status)&&WEXITSTATUS(status)==0);\n // Nonregular per-container locks must fail without blocking on FIFO I/O.\n runtime_state fifo(root/"fifo");fs::create_directory(fifo.state_dir_);req(mkfifo(fifo.state_lock_.c_str(),0600)==0);\n bool fifo_denied=false;try{auto l=fifo.lock();}catch(...){fifo_denied=true;}req(fifo_denied);\n // Check original-create generation remains distinguishable even if a\n // successor deliberately records the same numeric JID.\n auto generation=a.lock();struct stat original,current;req(fstat(generation.fd_,&original)==0);\n fs::remove_all(a.state_dir_);auto replacement=a.create();req(fstat(replacement.fd_,&current)==0);\n req(original.st_dev!=current.st_dev||original.st_ino!=current.st_ino);\n generation.close();replacement.close();\n static_assert(!std::is_copy_constructible_v<runtime_state::locked_state>);\n static_assert(std::is_nothrow_move_constructible_v<runtime_state::locked_state>);\n int moved_fd;\n {auto first=a.lock();moved_fd=first.fd_;auto moved=std::move(first);req(first.fd_==-1&&moved.fd_==moved_fd);}\n errno=0;req(fcntl(moved_fd,F_GETFD)==-1&&errno==EBADF);\n req(!fs::is_regular_file(root/".ocijail-state.lock/state.json"));\n fs::remove(root/".ocijail-state.lock");fs::create_symlink(root/"a/state.lock",root/".ocijail-state.lock");\n bool denied=false;try{auto l=a.lock();}catch(...){denied=true;}req(denied);\n std::cout<<"11 actual lifecycle scenarios PASS (filesystem locks, publication, ownership, generation, cleanup, special-file refusal)\\n";\n}\n'
UPDATE_PREFIX = '\n#include <nlohmann/json.hpp>\n#include <iostream>\n#include <fstream>\n#include <optional>\n#include <system_error>\n#include <string>\n#include <stdexcept>\n#include <cerrno>\nusing json=nlohmann::json;\nint held=0,calls=0,found=17,error_code=0; bool present=true,mask_present=true;\nstd::string looked; json record;\n\nint cpuset_setaffinity(int level,int which,int jid,size_t size,const int*) {\n if(held!=1||level!=3||which!=CPU_WHICH_JAIL||jid!=17||size!=sizeof(int))throw std::runtime_error("bad syscall contract");\n ++calls;errno=error_code;return error_code?-1:0;\n}\nnamespace ocijail {\nstruct runtime_state {\n struct guard{guard(){++held;}~guard(){--held;}guard(const guard&)=delete;};\n bool exists(){return present;} guard lock(){return guard{};}\n void load(){if(held!=1)throw std::runtime_error("unlocked load");}\n void check_status(){if(held!=1)throw std::runtime_error("unlocked status");}\n json& operator[](const char*s){return record[s];}bool contains(const char*s){return record.contains(s);}\n};\nstruct main_app{runtime_state get_runtime_state(const std::string&){return {};}};\nstruct jail{static jail find(const std::string& n){if(held!=1)throw std::runtime_error("unlocked find");looked=n;return{};}int jid(){return found;}};\nstd::optional<int> update_cpu_mask(const json&){return mask_present?std::optional<int>(1):std::nullopt;}\nstruct update{main_app& app_;std::string id_,resources_;void run();};\n'
UPDATE_POST = '\n}\nint main(int argc,char**argv){\n if(argc!=2)return 2;\n ocijail::main_app app;\n auto run=[&](std::string id,bool success){\n  ocijail::update u{app,id,argv[1]};bool ok=true;try{u.run();}catch(const std::exception&){ok=false;}\n  if(ok!=success||held!=0)throw std::runtime_error("outcome/lock mismatch");\n };\n auto reset=[](){calls=0;found=17;error_code=0;present=true;mask_present=true;looked.clear();record={{"jid",17},{"status","running"}};};\n auto require=[](bool b){if(!b)throw std::runtime_error("test failed");};\n reset();run("c",true);require(calls==1&&looked=="c");\n reset();record["parent_jail"]="pod";run("c",true);require(calls==1&&looked=="pod.c");\n reset();found=18;run("c",false);require(calls==0);\n reset();record["status"]="stopped";run("c",false);require(calls==0&&looked.empty());\n reset();present=false;run("c",false);require(calls==0);\n reset();record["jid"]=0;run("c",false);require(calls==0);\n reset();error_code=EPERM;run("c",false);require(calls==1);\n reset();mask_present=false;run("c",true);require(calls==0&&looked=="c");\n reset();run("../c",false);require(calls==0&&looked.empty());\n std::cout<<"9 actual update::run lifecycle scenarios PASS (stubbed state/jail/syscall)\\n";\n}\n'

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', type=pathlib.Path, required=True)
    ap.add_argument('--json-include', type=pathlib.Path, required=True)
    ap.add_argument('--cxx', default='c++')
    args = ap.parse_args()
    src = args.source / 'ocijail'
    h = (src / 'main.h').read_text()
    m = (src / 'main.cpp').read_text()
    guard = h[h.index('    struct locked_state {'):h.index('\n\n   public:')]
    methods = m[m.index('runtime_state::locked_state::~locked_state()'):m.index('namespace {\n// Serialize')]
    helper = m[m.index('namespace {\n// Serialize'):m.index('\nvoid runtime_state::remove_all()')]
    helper = helper.replace('::flock(fd, LOCK_EX)', 'observed_root_flock(fd, LOCK_EX)')
    locking = m[m.index('runtime_state::locked_state runtime_state::lock()'):m.index('\nvoid runtime_state::check_status()')]
    locking = locking.replace('::flock(fd, LOCK_EX)', 'observed_flock(fd, LOCK_EX)')
    state = 'struct runtime_state {\n' + guard + r"""
 fs::path state_dir_,state_lock_;
 explicit runtime_state(fs::path p):state_dir_(p),state_lock_(p/"state.lock"){}
 locked_state create();locked_state lock();
};
"""
    update = (src / 'update.cpp').read_text()
    run = update[update.index('void update::run()'):update.rindex('} // namespace ocijail')]
    with tempfile.TemporaryDirectory(prefix='ocijail-lifecycle-') as tmp:
        work = pathlib.Path(tmp)
        (work / 'resources.json').write_text('{}')
        for name, text, arg in [('lifecycle', PREFIX+state+methods+helper+locking+POST, work/'state'),
                                 ('update', UPDATE_PREFIX+run+UPDATE_POST, work/'resources.json')]:
            path = work / (name+'.cpp'); path.write_text(text)
            subprocess.run(['nice','-n','20',args.cxx,'-std=c++20','-Wall','-Wextra','-Werror',
                '-isystem',str(args.json_include),str(path),'-o',str(work/name)],check=True,timeout=120)
            subprocess.run([str(work/name),str(arg)],check=True,timeout=30)
if __name__ == '__main__':
    main()
