from pathlib import Path
import argparse, subprocess, tempfile
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True,help='patched WRKSRC');p.add_argument('--json-include',type=Path,required=True);p.add_argument('--cxx',default='c++');a=p.parse_args()
f=Path(__file__).resolve().parent
s=(a.source/'ocijail/exec.cpp').read_text();body=s[s.index('void exec::run() {'):s.rindex('}  // namespace ocijail')].replace('void exec::run()', 'void Exec::run()')
with tempfile.TemporaryDirectory(prefix='ocijail-exec-test-') as d:
 w=Path(d);(w/'test.cpp').write_text((f/'ocijail-exec-test-prefix.h').read_text()+body+(f/'ocijail-exec-test-suffix.h').read_text())
 subprocess.run(['nice','-n','20',a.cxx,'-std=c++20','-Wall','-Wextra','-Werror','-I'+str(a.source),'-isystem',str(a.json_include),str(w/'test.cpp'),'-Wl,--wrap=fork','-o',str(w/'test')],check=True,timeout=120)
 for name,code in [('foreground',42),('foreground-replaced',70),('normal',0),('ignored-sigchld',0),('stopped',70),('created',70),('bad-pid',70),('mismatch',70),('fork-fail',70),('pre-fail',1),('validate-fail',1),('attach-fail',1),('attached-mismatch',1),('child-exit',70),('pidfile-fail',70)]:
  q=w/name;q.mkdir();r=subprocess.run([str(w/'test'),name,str(q)],capture_output=True,text=True,timeout=25)
  assert r.returncode==code,(name,r.returncode,r.stderr)
  events=(q/'events').read_text().splitlines() if (q/'events').exists() else []
  if code in [0,42]:
   assert 'exec' in events,(name,events)
   assert events.index('attach')<events.index('attached-jid=42')<events.index('validate')<events.index('exec'),events
   assert 'lock-close' in events,events
  else: assert 'exec' not in events,(name,events)
  if name=='bad-pid':assert 'check-status' not in events,events
  if name in ['stopped','created','mismatch','bad-pid','fork-fail','pidfile-fail']:assert 'pre-start' not in events,events
  print('PASS',name,flush=True)
 print('15 actual exec::run groups; real fork/channel, jail/process boundaries stubbed')
