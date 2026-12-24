from pathlib import Path
import argparse,subprocess,tempfile
r=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--json-include',type=Path,required=True);p.add_argument('--cxx',default='c++');args=p.parse_args()
s=(args.source/'ocijail/create.cpp').read_text();m=(args.source/'ocijail/main.cpp').read_text()
report=m[m.index('json runtime_state::report() const {'):m.index('runtime_state::locked_state runtime_state::lock()')].replace('runtime_state::report','State::report')
lambdas=s[s.index('    bool poststop_on_failure = false;'):s.index('    auto start_wait = state.get_state_dir()')].replace('std::optional<jail>','std::optional<Jail>')
parent=s[s.index('        struct stat original_lock;'):s.index('        char status = 1;')]
a=s.index('        if (status != 0) {');child=s[a:s.index('        ::exit(status);',a)]
t=(r/'ocijail-create-poststop-test.cpp.in').read_text().replace('@REPORT@',report).replace('@LAMBDAS@',lambdas).replace('@PARENT@',parent).replace('@CHILD_FAILURE@',child)
j=str(args.json_include)
with tempfile.TemporaryDirectory(prefix='ocijail-poststop-') as d:
 w=Path(d);(w/'test.cpp').write_text(t)
 subprocess.run(['nice','-n','20',args.cxx,'-std=c++20','-Wall','-Wextra','-Werror','-isystem',j,str(w/'test.cpp'),'-o',str(w/'test')],check=True,timeout=120)
 subprocess.run([str(w/'test')],check=True,timeout=20)
 print('15 actual create cleanup/order/state-report groups PASS')
