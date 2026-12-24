#!/usr/bin/env python3.12
"""Verify full functional selection and generated safeguards without guest access."""
import argparse,hashlib,json,subprocess,sys
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__);p.add_argument('--work',type=Path,required=True);p.add_argument('--critest-binary',type=Path,required=True);a=p.parse_args()
w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work directory under /usr/obj required')
w.mkdir(mode=0o700);tool=Path(__file__).with_name('check-cri-sandbox-lab.py')
base=[sys.executable,str(tool),'--work',str(w/'guard'),'--control-plane','/usr/obj/unused-cp','--worker','/usr/obj/unused-worker','--label','full-selection','--suite','full-functional','--standalone-worker','--critest-binary',str(a.critest_binary),'--critest-sha256','0'*64,'--image-inventory','/usr/obj/unused-inventory.json','--image-storage-budget-bytes',str(2*1024**3),'--test-image','example.invalid/utility@sha256:'+'1'*64,'--web-image','example.invalid/web@sha256:'+'2'*64,'--hostnet-image','example.invalid/hostnet@sha256:'+'3'*64]
r={'result':'RUNNING','scope':'Local guards and exact upstream dry-run only; no guest contact','checks':[],'runner_sha256':hashlib.sha256(tool.read_bytes()).hexdigest()}
try:
 for flag in ('--web-image','--hostnet-image','--image-inventory','--image-storage-budget-bytes'):
  args=base.copy();i=args.index(flag);del args[i:i+2]
  z=subprocess.run(args,capture_output=True,text=True,timeout=60)
  assert z.returncode==2 and not (w/'guard').exists(),flag
  r['checks'].append('reject missing '+flag)
 z=subprocess.run(base,capture_output=True,text=True,timeout=60)
 g=json.loads((w/'guard/result.json').read_text());assert z.returncode!=0 and g['error']=='local test binary hash mismatch'
 script=(w/'guard/run.sh').read_text();subprocess.run(['sh','-n',str(w/'guard/run.sh')],check=True)
 assert 'service kubelet' not in script and '--ginkgo.skip=benchmark' in script
 assert '--benchmarking-params-file' not in script and '20 percent reserve' in script
 assert '12000,12001,12002,12003' in script
 for name in ('images-before.json','images-after.json','pf-before.txt','pf-after.txt','cni-before.txt','cni-after.txt'):assert name in script,name
 yaml=(w/'guard/test-images.yaml').read_text()
 for name in ('defaultTestContainerImage','webServerTestImage','hostNetWebServerTestImage'):assert name+':' in yaml,name
 r['checks'].append('generated image/network/storage/service guards and shell syntax')
 cmd=[str(a.critest_binary),'--ginkgo.dry-run','--ginkgo.no-color','--ginkgo.fail-on-empty','--ginkgo.focus='+g['focus'],'--ginkgo.json-report='+str(w/'selection.json'),'--runtime-endpoint=unix:///nonexistent-full-selection.sock','--image-endpoint=unix:///nonexistent-full-selection.sock']+g['suite_flags']
 z=subprocess.run(cmd,capture_output=True,text=True,timeout=90);(w/'selection.log').write_text(z.stdout+z.stderr);assert z.returncode==0
 names=[' '.join(x['ContainerHierarchyTexts']+[x['LeafNodeText']]) for suite in json.loads((w/'selection.json').read_text()) for x in suite['SpecReports'] if x.get('LeafNodeType')=='It' and x['State']!='skipped']
 expected=json.loads(tool.with_name('cri-functional-cases.json').read_text());assert len(names)==len(expected)==67 and set(names)==set(expected)
 r['checks'].append('exact 67 functional upstream cases, no benchmarks');r['selected']=sorted(names);r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(r['result']);raise SystemExit(r['result']!='PASS')
