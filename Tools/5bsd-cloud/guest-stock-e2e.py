#!/usr/bin/env python3
"""Run selected stock Kubernetes E2E cases on a marked, single-worker lab cluster."""
import argparse,hashlib,json,os,re,subprocess,time
from pathlib import Path
from stock_e2e_evidence import observe_pod, validate_pods, wait_for_readyz
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
p.add_argument('--binary',type=Path,required=True)
p.add_argument('--node',default='5bsd-pf-worker')
p.add_argument('--suite',choices=['configmap-env','configmap-secret','configmap-secret-volumes','volume-updates','security-nonewprivs','security-run-as-user','security-readonly-rootfs'],default='configmap-env')
p.add_argument('--kubeconfig',type=Path,default=Path('/etc/kubernetes/admin.conf'))
p.add_argument('--native-agnhost-digest',help='Verified native agnhost manifest SHA256; uses the disposable loopback registry')
p.add_argument('--native-nonewprivs-digest',help='Verified native nonewprivs manifest SHA256; uses the disposable loopback registry')
a=p.parse_args();w=a.work.resolve()
if a.native_agnhost_digest and a.native_nonewprivs_digest:p.error('select only one native fixture')
if a.native_nonewprivs_digest:
 if a.suite!='security-nonewprivs':p.error('native nonewprivs requires the security suite')
 if not re.fullmatch('sha256:[0-9a-f]{64}',a.native_nonewprivs_digest):p.error('native manifest SHA256 required')
fixture_digest=a.native_agnhost_digest or a.native_nonewprivs_digest
fixture_name='nonewprivs' if a.native_nonewprivs_digest else 'agnhost'
if a.native_agnhost_digest:
 if a.suite not in ('configmap-secret-volumes','volume-updates'):p.error('native agnhost is qualified only by agnhost volume suites')
 if not re.fullmatch('sha256:[0-9a-f]{64}',a.native_agnhost_digest):p.error('native manifest SHA256 required')
# Prevent ambient image overrides from silently changing the claimed fixtures.
e2e_env=os.environ.copy()
for key in ('KUBE_TEST_REPO','KUBE_TEST_REPO_LIST'):e2e_env.pop(key,None)
if not Path('/etc/5bsd-cloud-disposable').is_file():p.error('marked disposable Linux test client required')
if w.exists() or not str(w).startswith('/var/tmp/5bsd-e2e-'):p.error('new /var/tmp/5bsd-e2e- directory required')
if not a.kubeconfig.is_file() or a.kubeconfig.stat().st_mode & 0o077:p.error('private kubeconfig required')
kubeconfig='--kubeconfig='+str(a.kubeconfig.resolve())
os.umask(0o077);w.mkdir()
binary_hash='5ceb789ac25b3b3031a0f389373766cb77e7d18998c6c4d45a4a7a18aa71ee91'
expected={'[sig-node] ConfigMap should be consumable via environment variable [NodeConformance] [Conformance]','[sig-node] ConfigMap should be consumable via the environment [NodeConformance] [Conformance]'}
namespace_pod_counts={'configmap-':2}
pod_name_prefixes=('pod-configmaps-','pod-secrets-','pod-secret-')
if a.suite=='configmap-secret':
 expected={
  '[sig-node] ConfigMap should be consumable as environment variable names with various prefixes [Conformance]',
  '[sig-node] ConfigMap should be consumable via environment variable [NodeConformance] [Conformance]',
  '[sig-node] ConfigMap should be consumable via the environment [NodeConformance] [Conformance]',
  '[sig-node] ConfigMap should fail to create ConfigMap with empty key [Conformance]',
  '[sig-node] ConfigMap should run through a ConfigMap lifecycle [Conformance]',
  '[sig-node] ConfigMap should update ConfigMap successfully [NodeConformance] [Conformance]',
  '[sig-node] Secrets should be consumable as environment variable names variable names with various prefixes [Conformance]',
  '[sig-node] Secrets should be consumable from pods in env vars [NodeConformance] [Conformance]',
  '[sig-node] Secrets should be consumable via the environment [NodeConformance] [Conformance]',
  '[sig-node] Secrets should fail to create secret due to empty secret key [Conformance]',
  '[sig-node] Secrets should patch a secret [Conformance]',
 }
 namespace_pod_counts={'configmap-':3,'secrets-':3}
if a.suite=='configmap-secret-volumes':
 expected={
  '[sig-storage] ConfigMap should be consumable from pods in volume [NodeConformance] [Conformance]',
  '[sig-storage] ConfigMap should be consumable from pods in volume as non-root [NodeConformance] [Conformance]',
  '[sig-storage] ConfigMap should be consumable from pods in volume with defaultMode set [LinuxOnly] [NodeConformance] [Conformance]',
  '[sig-storage] ConfigMap should be consumable from pods in volume with mappings [NodeConformance] [Conformance]',
  '[sig-storage] ConfigMap should be consumable from pods in volume with mappings and Item mode set [LinuxOnly] [NodeConformance] [Conformance]',
  '[sig-storage] ConfigMap should be consumable from pods in volume with mappings as non-root [NodeConformance] [Conformance]',
  '[sig-storage] Secrets should be consumable from pods in volume [NodeConformance] [Conformance]',
  '[sig-storage] Secrets should be consumable from pods in volume as non-root with defaultMode and fsGroup set [LinuxOnly] [NodeConformance] [Conformance]',
  '[sig-storage] Secrets should be consumable from pods in volume with defaultMode set [LinuxOnly] [NodeConformance] [Conformance]',
  '[sig-storage] Secrets should be consumable from pods in volume with mappings [NodeConformance] [Conformance]',
  '[sig-storage] Secrets should be consumable from pods in volume with mappings and Item Mode set [LinuxOnly] [NodeConformance] [Conformance]',
 }
 namespace_pod_counts={'configmap-':6,'secrets-':5}
lifecycle='succeeded'
if a.suite=='volume-updates':
 expected={
  '[sig-storage] ConfigMap updates should be reflected in volume [NodeConformance] [Conformance]',
  '[sig-storage] ConfigMap optional updates should be reflected in volume [NodeConformance] [Conformance]',
  '[sig-storage] Secrets optional updates should be reflected in volume [NodeConformance] [Conformance]',
 }
 namespace_pod_counts={'configmap-':2,'secrets-':1}
 lifecycle='continuous'
if a.suite=='security-nonewprivs':
 prefix='[sig-node] Security Context when creating containers with AllowPrivilegeEscalation '
 expected={
  prefix+'should allow privilege escalation when true [LinuxOnly] [NodeConformance]',
  prefix+'should allow privilege escalation when not explicitly set and uid != 0 [LinuxOnly] [NodeConformance]',
  prefix+'should not allow privilege escalation when false [LinuxOnly] [NodeConformance] [Conformance]',
 }
 namespace_pod_counts={'security-context-test-':3}
 pod_name_prefixes=('alpine-nnp-',)
if a.suite=='security-run-as-user':
 prefix='[sig-node] Security Context When creating a container with runAsUser '
 expected={
  prefix+'should run the container with uid 65534 [LinuxOnly] [NodeConformance] [Conformance]',
  prefix+'should run the container with uid 0 [LinuxOnly] [NodeConformance]',
 }
 namespace_pod_counts={'security-context-test-':2}
 pod_name_prefixes=('busybox-user-',)
if a.suite=='security-readonly-rootfs':
 prefix='[sig-node] Security Context When creating a pod with readOnlyRootFilesystem '
 expected={
  prefix+'should run the container with readonly rootfs when readOnlyRootFilesystem=true [LinuxOnly] [NodeConformance]',
  prefix+'should run the container with writable rootfs when readOnlyRootFilesystem=false [NodeConformance] [Conformance]',
 }
 namespace_pod_counts={'security-context-test-':2}
 pod_name_prefixes=('busybox-readonly-',)
 lifecycle='readonly-rootfs'
namespace_prefixes=tuple(namespace_pod_counts)
focus='('+'|'.join(re.escape(n)+'$' for n in sorted(expected))+')'
k=['kubectl',kubeconfig,'--request-timeout=30s']
r={'result':'RUNNING','scope':'Selected unchanged official Kubernetes E2E cases; not full conformance','suite':a.suite,'lifecycle':lifecycle,'expected_pods_by_namespace_prefix':namespace_pod_counts,'expected':sorted(expected),'binary_sha256':binary_hash,'taint_removed':False,'taint_restored':False}
if fixture_digest:
 mapping=w/'image-repositories.yaml'
 mapping.write_text('promoterE2eRegistry: 127.0.0.1:5000/5bsd\n')
 e2e_env['KUBE_TEST_REPO_LIST']=str(mapping)
 r['fixture_override']={'repository_list':mapping.read_text(),'expected_image':'127.0.0.1:5000/5bsd/'+fixture_name+'@'+fixture_digest,'scope':'native 5BSD fixture; unchanged upstream test binary and assertions'}
watch=None;stream=None;original=None

def save():
 t=w/'result.tmp';t.write_text(json.dumps(r,indent=2)+'\n');t.replace(w/'result.json')
def api(args,name,timeout=45):
 try:z=subprocess.run(k+args,capture_output=True,text=True,timeout=timeout)
 except subprocess.TimeoutExpired as error:
  for suffix,value in [('stdout',error.stdout),('stderr',error.stderr)]:
   if isinstance(value,bytes):value=value.decode(errors='replace')
   (w/(name+'.'+suffix)).write_text(value or '')
  raise
 (w/(name+'.stdout')).write_text(z.stdout);(w/(name+'.stderr')).write_text(z.stderr)
 if z.returncode:raise RuntimeError(name+' API failed')
 return z.stdout

def selected(path):
 reports=json.loads(path.read_text())
 return [(' '.join(x['ContainerHierarchyTexts']+[x['LeafNodeText']]),x['State']) for suite in reports for x in suite['SpecReports'] if x.get('LeafNodeType')=='It' and x['State']!='skipped']

def watch_events():
 data=(w/'pod-watch.json').read_text();decoder=json.JSONDecoder();events=[]
 while data.strip():
  data=data.lstrip()
  try:event,end=decoder.raw_decode(data)
  except json.JSONDecodeError:break
  events.append(event);data=data[end:]
 return events
save()
try:
 assert hashlib.sha256(a.binary.read_bytes()).hexdigest()==binary_hash,'binary identity changed'
 dry=[str(a.binary),'--ginkgo.dry-run','--ginkgo.no-color','--ginkgo.fail-on-empty','--ginkgo.focus='+focus,'--ginkgo.json-report='+str(w/'selection.json')]
 with (w/'selection.log').open('w') as out:z=subprocess.run(dry,stdout=out,stderr=subprocess.STDOUT,timeout=120,env=e2e_env)
 assert z.returncode==0 and {n for n,_ in selected(w/'selection.json')}==expected and len(selected(w/'selection.json'))==len(expected),'unexpected stock test selection'
 r['readiness_preflight']={'budget_seconds':180,'required_consecutive_healthy':2,'observations':[]};save()
 def readiness_probe(timeout):
  observations=r['readiness_preflight']['observations'];item={'attempt':len(observations)+1}
  try:item['healthy']=api(['get','--raw=/readyz'],'readyz-before-'+str(item['attempt']),timeout=timeout).strip()=='ok'
  except (RuntimeError,subprocess.TimeoutExpired) as error:item.update(healthy=False,error=repr(error))
  observations.append(item);save();return item['healthy']
 wait_for_readyz(readiness_probe)
 nodes=json.loads(api(['get','nodes','-o','json'],'nodes-before'))['items']
 assert len(nodes)==2,'requires exactly two lab nodes'
 original=next(n for n in nodes if n['metadata']['name']==a.node)
 assert original['metadata']['labels']['kubernetes.io/os']=='freebsd'
 assert original['spec'].get('taints')==[{'key':'5bsd.io/os','value':'freebsd','effect':'NoSchedule'}],'unexpected worker taints'
 assert not original['spec'].get('unschedulable',False)
 for n in nodes:
  assert any(c['type']=='Ready' and c['status']=='True' for c in n['status']['conditions']),n['metadata']['name']+' not Ready'
  if n is not original:
   assert n['metadata']['labels']['kubernetes.io/os']=='linux'
   assert any(t['key']=='node-role.kubernetes.io/control-plane' and t['effect']=='NoSchedule' for t in n['spec'].get('taints',[]))
 before=json.loads(api(['get','namespaces','-o','json'],'namespaces-before'))
 baseline={n['metadata']['uid'] for n in before['items']}
 api(['get','pods','-A','-o','json'],'pods-before')
 patch=[{'op':'test','path':'/metadata/uid','value':original['metadata']['uid']},{'op':'test','path':'/spec/taints','value':original['spec']['taints']},{'op':'remove','path':'/spec/taints'}]
 # Mark restoration required before the request: an observation timeout may
 # happen after a successful API write.
 r['taint_removed']=True;save()
 api(['patch','node',a.node,'--type=json','-p',json.dumps(patch)],'remove-lab-taint')
 stream=(w/'pod-watch.json').open('w');err=(w/'pod-watch.stderr').open('w')
 watch=subprocess.Popen(['kubectl',kubeconfig,'--request-timeout=0','get','pods','-A','--watch','--output-watch-events','-o','json'],stdout=stream,stderr=err)
 end=time.monotonic()+40
 while (w/'pod-watch.json').stat().st_size==0 and watch.poll() is None and time.monotonic()<end:time.sleep(.5)
 assert watch.poll() is None and (w/'pod-watch.json').stat().st_size>0,'pod observer did not start'
 command=[str(a.binary),kubeconfig,'--provider=skeleton','--node-os-distro=custom','--ginkgo.no-color','--ginkgo.fail-on-empty','--ginkgo.focus='+focus,'--ginkgo.timeout=15m','--ginkgo.json-report='+str(w/'report.json'),'--report-dir='+str(w/'reports')]
 (w/'command.json').write_text(json.dumps(command,indent=2)+'\n')
 with (w/'run.log').open('w') as out:z=subprocess.run(command,stdout=out,stderr=subprocess.STDOUT,timeout=960,env=e2e_env)
 r['test_exit']=z.returncode;r['cases']=selected(w/'report.json');save()
 assert z.returncode==0 and len(r['cases'])==len(expected) and {n for n,_ in r['cases']}==expected and all(state=='passed' for _,state in r['cases']),'upstream E2E failure'
 r['result']='TESTS_PASSED_CLEANUP_PENDING'
except Exception as e:r.update(result='FAIL',error=repr(e))
finally:
 if watch is not None:
  watch.terminate()
  try:watch.wait(timeout=15)
  except subprocess.TimeoutExpired:watch.kill();watch.wait()
  stream.close();err.close()
 if r['taint_removed']:
  try:
   current=json.loads(api(['get','node',a.node,'-o','json'],'restore-node'))
   assert current['metadata']['uid']==original['metadata']['uid'],'worker replaced; refusing restoration'
   taints=current['spec'].get('taints',[])
   if not any(t==original['spec']['taints'][0] for t in taints):
    assert not any(t['key']=='5bsd.io/os' for t in taints),'worker OS taint changed'
    patch=[{'op':'test','path':'/metadata/uid','value':original['metadata']['uid']},{'op':'test','path':'/spec','value':current['spec']},{'op':'add','path':'/spec/taints','value':taints+original['spec']['taints']}]
    api(['patch','node',a.node,'--type=json','-p',json.dumps(patch)],'restore-lab-taint')
   verified=json.loads(api(['get','node',a.node,'-o','json'],'node-after'))
   assert original['spec']['taints'][0] in verified['spec'].get('taints',[])
   r['taint_restored']=True
  except Exception as e:r.update(result='FAIL',restoration_error=repr(e))
 try:
  if original is not None and 'baseline' in locals():
   # Upstream namespace deletion is asynchronous. Observe completion without
   # deleting/finalizing objects ourselves or weakening the no-leftovers gate.
   cleanup_deadline=time.monotonic()+120
   cleanup_attempt=0
   while True:
    cleanup_attempt+=1
    after=json.loads(api(['get','namespaces','-o','json'],'namespaces-after-'+str(cleanup_attempt)))
    r['remaining_test_namespaces']=[n['metadata']['name'] for n in after['items'] if n['metadata']['uid'] not in baseline and n['metadata']['name'].startswith(namespace_prefixes)]
    r['namespace_cleanup_observations']=cleanup_attempt
    save()
    if not r['remaining_test_namespaces']:break
    remaining=cleanup_deadline-time.monotonic()
    assert remaining>0,'test namespaces remain after cleanup deadline'
    time.sleep(min(2,remaining))
  if watch is not None:
   observed={}
   for e in watch_events():
    pod=e.get('object',{});m=pod.get('metadata',{})
    if m.get('namespace','').startswith(namespace_prefixes) and m.get('name','').startswith(pod_name_prefixes):
     observed[m['uid']]=observe_pod(observed.get(m['uid'],{}),pod)
   r['observed_test_pods']=observed
   if r['result']=='TESTS_PASSED_CLEANUP_PENDING':
    validate_pods(observed,a.node,namespace_pod_counts,lifecycle)
    if fixture_digest:
     expected_image=r['fixture_override']['expected_image']
     assert all(image==expected_image for pod in observed.values() for image in pod['images']),'native fixture image identity mismatch'
    if lifecycle=='continuous':
     for prefix,counts in {'configmap-':[1,3],'secrets-':[3]}.items():
      assert sorted(len(v['container_names']) for v in observed.values() if v['namespace'].startswith(prefix))==counts,'unexpected update-test container layout'
    assert r['taint_restored'];r['result']='PASS'
 except Exception as e:r.update(result='FAIL',evidence_error=repr(e))
 save()
print(json.dumps(r,indent=2));raise SystemExit(r['result']!='PASS')
