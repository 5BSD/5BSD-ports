import argparse, pathlib, subprocess, tempfile, unittest
parser=argparse.ArgumentParser()
parser.add_argument('--source',type=pathlib.Path,required=True)
parser.add_argument('--json-include',type=pathlib.Path,required=True)
parser.add_argument('--cxx',default='c++')
args, remaining=parser.parse_known_args()
HEADERS=args.json_include
SOURCE=args.source/'ocijail/main.cpp'
PRE=r'''
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <system_error>
#include <nlohmann/json.hpp>
using json=nlohmann::json;
std::string fault; int writes=0, closes=0, opened=-1;
int test_mkostemp(char* p,int flags) {
 if(flags!=O_CLOEXEC) throw std::runtime_error("CLOEXEC missing");
 if(fault=="open") {errno=EACCES;return -1;}
 int fd=::mkostemp(p,flags); opened=fd;
 if(fd>=0 && !(fcntl(fd,F_GETFD)&FD_CLOEXEC)) throw std::runtime_error("fd inherited");
 return fd;
}
int test_fchmod(int fd,mode_t mode) {
 if(fault=="mode") {errno=EPERM;return -1;} return ::fchmod(fd,mode);
}
ssize_t test_write(int fd,const void* p,size_t n) {
 ++writes;
 if(fault=="write" && writes==2) {errno=ENOSPC;return -1;}
 if(fault=="zero") return 0;
 if(fault=="eintr" && writes==1) {errno=EINTR;return -1;}
 return ::write(fd,p,n>3?3:n);
}
int test_close(int fd) {
 ++closes; int r=::close(fd);
 if(fault=="close") {errno=EIO;return -1;} return r;
}
int test_rename(const char* a,const char* b) {
 if(fault=="rename") {errno=EIO;return -1;} return ::rename(a,b);
}
struct runtime_state {
 std::filesystem::path state_json_; json state_; void save();
};
#define mkostemp test_mkostemp
#define fchmod test_fchmod
#define write test_write
#define close test_close
#define rename test_rename
'''
POST=r'''
#undef mkostemp
#undef fchmod
#undef write
#undef close
#undef rename
std::string bytes(const std::filesystem::path& p) {std::ifstream f(p);return {std::istreambuf_iterator<char>(f),{}};}
void require(bool b,const char* s) {if(!b) throw std::runtime_error(s);}
int main(int argc,char** argv) {
 try {
 require(argc==3,"arguments"); fault=argv[1];
 std::filesystem::path root=argv[2], path=root/"state.json";
 const std::string previous="{\"generation\":\"old\"}";
 if(fault!="first") {std::ofstream f(path);f<<previous;}
 if(fault=="symlink") {
  std::filesystem::rename(path,root/"victim");std::filesystem::create_symlink(root/"victim",path);
 }
 struct stat before{}; if(fault!="first") require(lstat(path.c_str(),&before)==0,"prior stat");
 runtime_state s{path,json{{"generation","new"},{"payload",std::string(10000,'x')}}};
 if(fault=="serialize") s.state_["bad"]=std::string(1,char(0xff));
 bool failed=false; int error=0; try {s.save();} catch(const std::system_error& e) {failed=true;error=e.code().value();} catch(const json::exception&) {failed=true;error=-1;}
 bool expected=fault=="open"||fault=="mode"||fault=="write"||fault=="zero"||fault=="close"||fault=="rename"||fault=="serialize";
 require(failed==expected,"unexpected outcome");
 int expected_error=fault=="open"?EACCES:fault=="mode"?EPERM:fault=="write"?ENOSPC:(fault=="zero"||fault=="close"||fault=="rename")?EIO:fault=="serialize"?-1:0;
 require(error==expected_error,"wrong error propagated");
 if(opened>=0) {errno=0;require(fcntl(opened,F_GETFD)==-1&&errno==EBADF,"descriptor leak");}
 if(expected) {struct stat after{};require(lstat(path.c_str(),&after)==0&&before.st_dev==after.st_dev&&before.st_ino==after.st_ino,"prior inode changed on failure");}
 require(bytes(path)==(expected?previous:s.state_.dump()),"state bytes");
 if(!expected) {
  struct stat st;require(lstat(path.c_str(),&st)==0&&S_ISREG(st.st_mode)&&(st.st_mode&0777)==0600,"state type/mode");
 }
 if(fault=="symlink") require(bytes(root/"victim")==previous,"followed destination symlink");
 if(fault=="close") require(closes==1,"retried close");
 for(auto& e:std::filesystem::directory_iterator(root)) require(e.path().filename().string().find(".state.json.")!=0,"temporary leaked");
 std::cout<<"PASS "<<fault<<"\n";return 0;
 } catch(const std::exception& e) {std::cerr<<e.what()<<"\n";return 1;}
}
'''
class SaveTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.tmp=tempfile.TemporaryDirectory(prefix='ocijail-save-tests-')
  cls.root=pathlib.Path(cls.tmp.name)
  source=SOURCE.read_text()
  start=source.index('void runtime_state::save() {')
  end=source.index('\njson runtime_state::report()',start)
  (cls.root/'test.cpp').write_text(PRE+source[start:end]+POST)
  cls.binary=cls.root/'test'
  subprocess.run(['nice','-n','20',args.cxx,'-std=c++20','-Wall','-Wextra','-Werror','-isystem',str(HEADERS),str(cls.root/'test.cpp'),'-o',str(cls.binary)],check=True,timeout=120)
 @classmethod
 def tearDownClass(cls): cls.tmp.cleanup()
 def test_real_save(self):
  for fault in ['normal','first','symlink','eintr','open','mode','write','zero','close','rename','serialize']:
   with self.subTest(fault=fault):
    d=self.root/fault;d.mkdir()
    subprocess.run([str(self.binary),fault,str(d)],check=True,timeout=30)
if __name__=='__main__': unittest.main(argv=[__file__]+remaining)
