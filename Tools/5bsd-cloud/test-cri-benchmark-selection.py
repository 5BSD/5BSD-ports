#!/usr/bin/env python3.12
"""Verify benchmark selection and unchanged timing without contacting a guest."""
import argparse, hashlib, json, subprocess, sys
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--critest-binary',type=Path,required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new work under /usr/obj required')
w.mkdir(mode=0o700)
runner=Path(__file__).with_name('check-cri-sandbox-lab.py')
r={'result':'RUNNING','scope':'Local generated command guards and actual upstream benchmark dry-run; no guest contact','checks':[]}
try:
 cmd=[sys.executable,str(runner),'--work',str(w/'guard'),'--control-plane','/usr/obj/unused-control','--worker','/usr/obj/unused-worker','--label','benchmark-selection','--suite','pod-container-benchmark','--test-image','example.invalid/native@sha256:'+'1'*64,'--image-storage-budget-bytes',str(1024**3),'--standalone-worker','--critest-binary',str(a.critest_binary),'--critest-sha256','0'*64]
 z=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
 g=json.loads((w/'guard/result.json').read_text())
 assert z.returncode!=0 and g['error']=='local test binary hash mismatch'
 script=(w/'guard/run.sh').read_text()
 assert '--benchmark ' in script and '--ginkgo.skip=' in script
 assert '--benchmarking-params-file' not in script and 'service kubelet' not in script
 assert 'uncached image requires' in script and 'reserve' in script
 r['checks'].append('hash-guard-image-budget-and-default-timing-preserved')
 binary=a.critest_binary.resolve();assert binary.is_relative_to('/usr/obj')
 r['critest_sha256']=hashlib.sha256(binary.read_bytes()).hexdigest()
 command=[str(binary),'--ginkgo.dry-run','--ginkgo.no-color','--ginkgo.fail-on-empty','--ginkgo.focus='+g['focus'],'--ginkgo.json-report='+str(w/'selection.json'),'--runtime-endpoint=unix:///nonexistent-5bsd-cri-selection.sock','--image-endpoint=unix:///nonexistent-5bsd-cri-selection.sock']+g['suite_flags']
 z=subprocess.run(command,capture_output=True,text=True,timeout=90)
 (w/'selection.log').write_text(z.stdout+z.stderr)
 assert z.returncode==0
 names=[' '.join(x['ContainerHierarchyTexts']+[x['LeafNodeText']]) for suite in json.loads((w/'selection.json').read_text()) for x in suite['SpecReports'] if x.get('LeafNodeType')=='It' and x['State']!='skipped']
 assert names==['[k8s.io] PodSandbox benchmark about start a container from scratch benchmark about start a container from scratch'],names
 r['selected']=names;r['checks'].append('exact-upstream-benchmark-selected-no-validation-or-image-removal-specs')
 r['result']='PASS'
except Exception as e:r.update(result='FAIL',error=str(e))
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
