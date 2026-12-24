#!/usr/bin/env python3.12
"""Fetch bounded commit history into an isolated filtered repository and find ancestry.
Never update maintained fork caches, port pins, guest state or installed packages.
"""
import argparse,datetime,hashlib,json,os,re,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ('ports','release-report','work'):p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--fork',choices=('cri-o','kubelet','kubeadm','kube-proxy'),required=True)
p.add_argument('--depth',type=int,default=128)
a=p.parse_args();ports=a.ports.resolve();w=a.work.resolve()
if w.exists() or not 16<=a.depth<=2048 or not all(x.resolve().is_relative_to('/usr/obj') for x in (ports,a.release_report,w)):p.error('new work/inputs under /usr/obj; depth 16..2048')
os.umask(0o077);w.mkdir();repo=w/'history.git'
project='cri-o' if a.fork=='cri-o' else 'kubernetes'
fork=next(x for x in json.loads((ports/'Tools/5bsd-cloud/upstreams.json').read_text()) if x['name']==a.fork)
release=next(x for x in json.loads(a.release_report.read_text()) if x['name']==project)
assert all(re.fullmatch('[0-9a-f]{40}',x) for x in (fork['commit'],release['latest_commit']))
assert all(x.startswith('https://github.com/') for x in (fork['url'],release['url']))
r={'result':'RUNNING','scope':'bounded history fetch and ancestry only; no merge, build or runtime qualification','started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'fork':a.fork,'fork_commit':fork['commit'],'target_commit':release['latest_commit'],'target_tag':release['latest_tag'],'declared_baseline_commit':release['baseline_commit'],'depth':a.depth,'fetch_filter':'tree:0','release_report_sha256':hashlib.sha256(a.release_report.read_bytes()).hexdigest()}
def save():
 tmp=w/'result.tmp';tmp.write_text(json.dumps(r,indent=2)+'\n');tmp.replace(w/'result.json')
env=os.environ.copy();env['GIT_TERMINAL_PROMPT']='0'
def run(args,timeout=180):
 z=subprocess.run(args,env=env,capture_output=True,text=True,timeout=timeout)
 with (w/'commands.log').open('a') as f:f.write(' '.join(args)+'\n'+z.stdout+z.stderr)
 return z
save()
try:
 assert run(['git','init','--bare',str(repo)]).returncode==0
 git=['git','--git-dir='+str(repo)]
 # Ancestry needs commits only. Excluding trees as well as blobs avoids
 # indexing the large vendored source tree for every historical revision.
 for name,url,commit in [('fork',fork['url'],fork['commit']),('release',release['url'],release['latest_commit'])]:
  r['phase']='fetch-'+name;save()
  z=run(git+['fetch','--no-tags','--filter=tree:0','--depth='+str(a.depth),url,commit+':refs/5bsd/'+name])
  assert z.returncode==0,'history fetch failed: '+name
  assert run(git+['rev-parse','refs/5bsd/'+name]).stdout.strip()==commit
 r['phase']='merge-base';save()
 z=run(git+['merge-base','--all',fork['commit'],release['latest_commit']])
 if z.returncode==1:r.update(result='INCOMPLETE_HISTORY',reason='No common ancestor found within bounded shallow history; does not prove unrelated histories')
 else:
  assert z.returncode==0
  bases=z.stdout.splitlines();assert bases and all(re.fullmatch('[0-9a-f]{40}',x) for x in bases)
  r['merge_bases']=bases
  if len(bases)!=1:r.update(result='MULTIPLE_BASES',reason='Review recursive merge-base semantics before constructing a candidate')
  else:
   base=bases[0];r['declared_baseline_is_actual_merge_base']=base==release['baseline_commit']
   z=run(git+['log','--format=%H %cs %s',base+'..'+fork['commit']]);assert z.returncode==0
   (w/'fork-commits.txt').write_text(z.stdout);r['fork_commit_count']=len(z.stdout.splitlines())
   # Boundary files are retained so reviewers can assess depth-limited evidence.
   r['shallow_boundaries']=(repo/'shallow').read_text().splitlines() if (repo/'shallow').exists() else []
   z=run(git+['rev-list',fork['commit'],release['latest_commit'],'--not',base]);assert z.returncode==0
   r['unresolved_shallow_boundaries']=sorted(set(z.stdout.splitlines()) & set(r['shallow_boundaries']))
   r['history_repository']=str(repo)
   r['result']='INCOMPLETE_HISTORY' if r['unresolved_shallow_boundaries'] else 'VERIFIED_MERGE_BASE'
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps({k:r[k] for k in ('result','fork','merge_bases','fork_commit_count','unresolved_shallow_boundaries','error') if k in r},indent=2));raise SystemExit(r['result'] not in ('VERIFIED_MERGE_BASE','INCOMPLETE_HISTORY','MULTIPLE_BASES'))
