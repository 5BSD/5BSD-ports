#!/usr/bin/env python3.12
"""Prepare an isolated source merge preview from verified bounded ancestry."""
import argparse,hashlib,json,os,re,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
for n in ('ports','ancestry-report','work'):p.add_argument('--'+n,type=Path,required=True)
a=p.parse_args();ports=a.ports.resolve();w=a.work.resolve()
if w.exists() or not all(x.resolve().is_relative_to('/usr/obj') for x in (ports,a.ancestry_report,w)):p.error('new work/inputs under /usr/obj required')
os.umask(0o077);w.mkdir();r={'result':'RUNNING','scope':'ancestry-based source merge preview only; no pins, local port patches, build or runtime changes','forks':{}}
def save():(w/'result.json').write_text(json.dumps(r,indent=2)+'\n')
save()
try:
 proof=json.loads(a.ancestry_report.read_text());assert proof['result']=='VERIFIED_MERGE_BASE' and not proof['unresolved_shallow_boundaries']
 name=proof['fork'];item=next(x for x in json.loads((ports/'Tools/5bsd-cloud/upstreams.json').read_text()) if x['name']==name)
 assert item['commit']==proof['fork_commit'],'fork tracking changed'
 repo=Path(proof['history_repository']).resolve();assert repo.is_relative_to('/usr/obj')
 git=['git','--git-dir='+str(repo)];fork=proof['fork_commit'];target=proof['target_commit'];base=proof['merge_bases'][0]
 env=os.environ.copy();env['GIT_TERMINAL_PROMPT']='0'
 def run(args):return subprocess.run(git+args,env=env,capture_output=True,text=True,timeout=180)
 z=run(['merge-base','--all',fork,target]);assert z.returncode==0 and z.stdout.splitlines()==[base]
 z=run(['rev-list',fork,target,'--not',base]);assert z.returncode==0
 boundaries=(repo/'shallow').read_text().splitlines() if (repo/'shallow').exists() else []
 assert not set(boundaries)&set(z.stdout.splitlines()),'relevant ancestry is truncated'
 r.update(ancestry_report_sha256=hashlib.sha256(a.ancestry_report.read_bytes()).hexdigest(),baseline=base,target=target,target_tag=proof['target_tag']);save()
 z=run(['merge-tree','--write-tree','--messages',fork,target])
 (w/'merge.stdout').write_text(z.stdout);(w/'merge.stderr').write_text(z.stderr)
 assert z.returncode in (0,1),'merge command failed'
 tree=z.stdout.splitlines()[0];assert re.fullmatch('[0-9a-f]{40}',tree)
 assert run(['update-ref','refs/5bsd/ancestry-merge-preview',tree]).returncode==0
 preview={'result':'TEXTUALLY_CLEAN' if z.returncode==0 else 'CONFLICTS','exit_code':z.returncode,'tree':tree,'repository':str(repo),'baseline_kind':'verified merge base with no relevant shallow boundary','local_patches':'NOT_APPLIED','build':'NOT_RUN','runtime':'NOT_RUN'}
 conflicts=[line for line in z.stdout.splitlines() if line.startswith('CONFLICT ')]
 r['forks'][name]={'fork_commit':fork,'merge_preview':preview,'conflicts':conflicts,'ports':{n:{} for n in [item['port']]+item.get('related_ports',[])}}
 z=run(['diff','--no-renames','--name-only',base,fork]);assert z.returncode==0;r['forks'][name]['fork_delta_paths']=z.stdout.splitlines()
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
finally:save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
