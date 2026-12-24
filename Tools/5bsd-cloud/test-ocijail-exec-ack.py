from pathlib import Path
import argparse,subprocess,tempfile
r=Path(__file__).resolve().parent
p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--json-include',type=Path,required=True);p.add_argument('--cxx',default='c++');a=p.parse_args()
src=a.source;j=a.json_include
with tempfile.TemporaryDirectory(prefix='ocijail-exec-ack-') as tmp:
 w=Path(tmp)
 subprocess.run(['nice','-n','20',a.cxx,'-std=c++20','-Wall','-Wextra','-Werror','-I'+str(src),str(r/'ocijail-exec-watch-test.cpp'),'-o',str(w/'watch')],check=True,timeout=120)
 subprocess.run([str(w/'watch')],check=True,timeout=40)
 for kind in ['exec','start']:
  text=(src/'ocijail'/f'{kind}.cpp').read_text()
  body=text[text.index(f'void {kind}::run() {{'):text.rindex('}  // namespace ocijail')].replace(f'void {kind}::run()',f'void {kind.title()}::run()')
  helpers=text[text.index('namespace {'):text.index('void start::init')] if kind=='start' else ''
  (w/f'{kind}.cpp').write_text((r/f'ocijail-{kind}-ack-prefix.h').read_text()+helpers+body+(r/f'ocijail-{kind}-ack-suffix.h').read_text())
  subprocess.run(['nice','-n','20',a.cxx,'-std=c++20','-Wall','-Wextra','-Werror','-I'+str(src),'-isystem',str(j),str(w/f'{kind}.cpp'),'-Wl,--wrap='+('fork' if kind=='exec' else 'sysctl'),'-o',str(w/kind)],check=True,timeout=120)
  cases=['normal','ignored-sigchld','exec-fail','child-exit'] if kind=='exec' else ['normal','closed-writer','exec-fail','wrong-prison','changed-process','wrong-jail','no-reader','regular-fifo']
  for case in cases:
   d=w/(kind+'-'+case);d.mkdir()
   result=subprocess.run([str(w/kind),case,str(d)],capture_output=True,text=True,timeout=25)
   expected=0 if case in ['normal','ignored-sigchld','closed-writer'] else 70
   assert result.returncode==expected,(kind,case,result.returncode,result.stderr)
   events=(d/'events').read_text().splitlines() if (d/'events').exists() else []
   if kind=='start':assert events==(['save=running','poststart'] if case=='normal' else []),(case,events)
   if case=='exec-fail':assert 'exited before exec' in result.stderr,result.stderr
   if case=='changed-process':assert 'changed during watch' in result.stderr,result.stderr
   if case=='wrong-prison':assert 'identity mismatch' in result.stderr,result.stderr
   print('PASS',kind,case,flush=True)
