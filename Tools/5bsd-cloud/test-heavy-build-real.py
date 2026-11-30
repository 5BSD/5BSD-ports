#!/usr/bin/env python3.12
"""Explicit isolated /tmp lockf regression; no shared build lock or compilation."""
import importlib.util,json,os,pathlib,subprocess,sys,tempfile,time
helper=pathlib.Path(__file__).resolve().with_name('run-heavy-build.py')
spec=importlib.util.spec_from_file_location('h',helper);h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
root=pathlib.Path(tempfile.mkdtemp(prefix='heavy-queue-real-'));repo=root/'source';repo.mkdir();work=root/'evidence';work.mkdir()
subprocess.run(['git','init','-q',str(repo)],check=True)
subprocess.run(['git','-C',str(repo),'-c','user.name=Queue Test','-c','user.email=queue-test@localhost','commit','-q','--allow-empty','-m','fixture'],check=True)
lock=root/'private.lock';ready=root/'ready';release=root/'release';count=root/'executed'
holdercode='''import pathlib,time,sys
ready,release=map(pathlib.Path,sys.argv[1:]);ready.write_text('ready')
end=time.monotonic()+60
while not release.exists():
 if time.monotonic()>=end: raise SystemExit(1)
 time.sleep(.05)
'''
holder=subprocess.Popen(['/usr/bin/lockf','-t','0',str(lock),sys.executable,'-c',holdercode,str(ready),str(release)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
try:
 end=time.monotonic()+30
 while not ready.exists():
  if holder.poll() is not None:raise RuntimeError('holder exited before readiness')
  if time.monotonic()>end:raise RuntimeError('holder readiness timeout')
  time.sleep(.05)
 oldinode=lock.stat().st_ino
 req={'token':'real-private-lock-test','command':[sys.executable,'-c',"import pathlib,sys;p=pathlib.Path(sys.argv[1]);p.write_text(p.read_text()+'x' if p.exists() else 'x')",str(count)],'cwd':str(root),'source':str(repo),'source_state':h.source_state(str(repo)),'lock':str(lock),'lockf':'/usr/bin/lockf','inputs_sha256':{str(helper):h.digest(helper)}}
 def launch(command,log):
  with log.open('wb') as out:rc=subprocess.run(command,stdout=out,stderr=subprocess.STDOUT).returncode
  if rc==75:
   release.write_text('release')
   if holder.wait(timeout=30)!=0:raise RuntimeError('holder failure')
  return rc
 result=h.run_queue(work,req,30,interval=.1,launcher=launch)
 assert result['result']=='PASS',result
 assert count.read_text()=='x'
 assert len(result['attempts'])==2,result
 # no-k holder removed its inode; a new path exists after contender -k.
 assert lock.exists()
 print(json.dumps({'result':'PASS','evidence':str(root),'attempts':len(result['attempts']),'execution_count':1,'original_inode':oldinode,'current_inode':lock.stat().st_ino,'holder_exit':holder.returncode}))
finally:
 if holder.poll() is None:
  release.write_text('release')
  try:holder.wait(timeout=10)
  except subprocess.TimeoutExpired:holder.terminate();holder.wait(timeout=10)
