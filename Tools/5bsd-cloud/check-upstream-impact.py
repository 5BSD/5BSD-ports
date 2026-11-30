#!/usr/bin/env python3.12
"""Inventory overlapping upstream/fork/local-port paths from cached snapshots.
This is review triage, not a merge, ancestry proof or compatibility test.
"""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ('ports','cache','release-report','work'):p.add_argument('--'+n,type=Path,required=True)
p.add_argument('--project',choices=('kubernetes','cri-o'),default='kubernetes')
p.add_argument('--merge-preview',action='store_true',help='write isolated candidate trees using the declared baseline; never update port pins or fork refs')
a=p.parse_args();ports=a.ports.resolve();cache=a.cache.resolve();work=a.work.resolve()
if work.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (ports,cache,a.release_report,work)):p.error('inputs and new work must be under /usr/obj')
os.umask(0o077);work.mkdir()
release=next(x for x in json.loads(a.release_report.read_text()) if x['name']==a.project)
base=release['baseline_commit'];target=release['latest_commit']
assert all(re.fullmatch('[0-9a-f]{40}',x) for x in (base,target))
release_objects=cache/(a.project+'-releases.git')/'objects'
fork_names=('kubelet','kube-proxy','kubeadm') if a.project=='kubernetes' else ('cri-o',)
tracking=json.loads((ports/'Tools/5bsd-cloud/upstreams.json').read_text())
r={'result':'RUNNING','project':a.project,'scope':'path overlap triage using declared release baseline; no merge, ancestry, semantic conflict, build or runtime qualification','release_report_sha256':hashlib.sha256(a.release_report.read_bytes()).hexdigest(),'baseline':base,'target':target,'target_tag':release['latest_tag'],'forks':{}}
def save():(work/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
 for item in [x for x in tracking if x['name'] in fork_names]:
  if a.merge_preview and item.get('fork_base_commit',base)!=base:
   raise RuntimeError('declared release baseline differs from verified fork base; use check-fork-ancestry.py and prepare-ancestry-merge.py')
  repo=cache/(item['name']+'.git');env=os.environ.copy();env['GIT_ALTERNATE_OBJECT_DIRECTORIES']=str(release_objects)
  def git(*args):return subprocess.check_output(['git','--git-dir='+str(repo),*args],env=env)
  fork=item['commit']
  for commit in (base,target,fork):assert git('rev-parse',commit+'^{commit}').decode().strip()==commit
  def paths(left,right):return set(x.decode() for x in git('diff','--no-renames','--name-only','-z',left,right).split(b'\0') if x)
  upstream=paths(base,target);delta=paths(base,fork)
  row={'fork_commit':fork,'upstream_changed_count':len(upstream),'fork_delta_count':len(delta),'upstream_changed_paths':sorted(upstream),'fork_delta_paths':sorted(delta),'overlap_paths':sorted(upstream&delta),'ports':{}}
  for portname in [item['port']]+item.get('related_ports',[]):
   port=ports/portname;makefile=(port/'Makefile').read_text();assert re.search(r'^GH_TAGNAME=\s*'+fork+r'$',makefile,re.M),'port pin differs from tracking manifest'
   local=set();unparsed=[]
   for patch in sorted((port/'files').glob('patch-*')):
    headers=[line[4:].split('\t',1)[0].strip() for line in patch.read_text().splitlines() if line.startswith('+++ ')]
    if not headers:unparsed.append(patch.name)
    for path in headers:
     if path!='/dev/null':local.add(path.removeprefix('b/'))
   # Also include maintained post-patch input/output paths in the Makefile.
   local.update(re.findall(r'\$\{WRKSRC\}/([A-Za-z0-9_./-]+)',makefile))
   row['ports'][portname]={'local_patch_or_makefile_paths':sorted(local),'upstream_overlap':sorted(local&upstream),'unparsed_patch_files':unparsed,'limitation':'path overlap does not cover semantic or dependency interactions'}
  if a.merge_preview:
   preview=work/(item['name']+'-preview.git')
   subprocess.run(['git','init','--bare',str(preview)],check=True,capture_output=True)
   # Borrow only already-cached objects; newly merged objects stay in this output.
   (preview/'objects/info/alternates').write_text(str(repo/'objects')+'\n'+str(release_objects)+'\n')
   command=['git','--git-dir='+str(preview),'merge-tree','--write-tree','--messages','--merge-base='+base,fork,target]
   merged=subprocess.run(command,capture_output=True,text=True)
   (work/(item['name']+'-merge.stdout')).write_text(merged.stdout)
   (work/(item['name']+'-merge.stderr')).write_text(merged.stderr)
   assert merged.returncode in (0,1),'merge preview failed to execute'
   tree=merged.stdout.splitlines()[0];assert re.fullmatch('[0-9a-f]{40}',tree),'missing candidate tree'
   subprocess.run(['git','--git-dir='+str(preview),'update-ref','refs/5bsd/candidate-tree',tree],check=True)
   row['merge_preview']={'exit_code':merged.returncode,'result':'TEXTUALLY_CLEAN' if merged.returncode==0 else 'CONFLICTS','tree':tree,'repository':str(preview),'baseline_kind':'explicit declared baseline, not a verified merge base','cache_dependency':'borrowed objects from existing caches; preserve caches','build':'NOT_RUN','runtime':'NOT_RUN'}
  r['forks'][item['name']]=row;save()
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps({'result':r['result'],'scope':r['scope'],'forks':{k:{'upstream_changed':v['upstream_changed_count'],'fork_changed':v['fork_delta_count'],'overlap':v['overlap_paths'],'merge_preview':v.get('merge_preview'),'port_overlaps':{n:d['upstream_overlap'] for n,d in v['ports'].items()}} for k,v in r['forks'].items()}},indent=2))
raise SystemExit(r['result']!='PASS')
