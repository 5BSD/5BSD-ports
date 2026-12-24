#!/usr/local/bin/python3.12
"""Exercise actual jail::attach body; syscall stub only, never host jail_attach."""
import argparse, pathlib, subprocess, tempfile
p=argparse.ArgumentParser();p.add_argument('--source',type=pathlib.Path,required=True);a=p.parse_args()
s=(a.source/'ocijail/jail.cpp').read_text();body=s[s.index('void jail::attach() {'):s.index('void jail::remove() {')]
prefix=r'''
#include <cerrno>
#include <system_error>
#include <cstdio>
static int wanted, failure, calls;
int jail_attach(int jid) { ++calls; if(jid!=wanted) throw std::runtime_error("wrong attach target"); if(failure){errno=failure;return -1;} return 0; }
class jail {public: int jid_;void attach();};
'''
suffix=r'''
int main(){for(int jid:{1,42,2147483647}) { for(int error:{0,EPERM,EINVAL,EINTR}){
 wanted=jid;failure=error;calls=0;bool reached=false;jail j{jid};
 try{j.attach();reached=true;}catch(const std::system_error& e){if(e.code().value()!=error)return 1;}
 if(calls!=1||reached!=(error==0))return 2;
} }
puts("PASS 12 actual jail::attach target/error boundaries; no host jail calls");}
'''
with tempfile.TemporaryDirectory(prefix='ocijail-attach-') as d:
 d=pathlib.Path(d);(d/'test.cpp').write_text(prefix+body+suffix)
 subprocess.run(['nice','-n','20','c++','-std=c++20','-Wall','-Wextra','-Werror',str(d/'test.cpp'),'-o',str(d/'test')],check=True)
 subprocess.run([str(d/'test')],check=True)
