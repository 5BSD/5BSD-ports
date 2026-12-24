import importlib.util,json,base64,tempfile,unittest,subprocess,shutil,io,tarfile,sys
from pathlib import Path
from unittest.mock import patch
T=Path(__file__).parent
spec=importlib.util.spec_from_file_location('q',T/'qualify-crio-linux-handler-lab.py');q=importlib.util.module_from_spec(spec);spec.loader.exec_module(q)
_temporary=None
W=None
def fixture(path,osname):
 # Same descriptor construction as test-mixed-lab-index; valid tiny tar payload.
 # Unit fixture is deliberately not executable and never enters a guest.
 import oci_lab_graph as g
 (path/'blobs/sha256').mkdir(parents=True)
 def put(raw,media):
  d=g.descriptor(raw,media);g.blob_path(path,d).write_bytes(raw);return d
 buf=io.BytesIO();raw=('unit fixture '+osname).encode()
 with tarfile.open(fileobj=buf,mode='w') as archive:
  info=tarfile.TarInfo('probe');info.size=len(raw);info.mode=0o755;archive.addfile(info,io.BytesIO(raw))
 layer=put(buf.getvalue(),'application/vnd.oci.image.layer.v1.tar')
 cfg=put(g.canonical({'os':osname,'architecture':'amd64','config':{'Cmd':['/probe','serve']},'rootfs':{'type':'layers','diff_ids':[layer['digest']]}}),g.CONFIG)
 top=put(g.canonical({'schemaVersion':2,'mediaType':g.MANIFEST,'config':cfg,'layers':[layer]}),g.MANIFEST);top['annotations']={'org.opencontainers.image.ref.name':'v1'}
 (path/'oci-layout').write_bytes(g.canonical({'imageLayoutVersion':'1.0.0'}));(path/'index.json').write_bytes(g.canonical({'schemaVersion':2,'manifests':[top]}));return top

def config():
 global _temporary,W
 if W is None:
  _temporary=tempfile.TemporaryDirectory(prefix='mixed-qualifier-unit-');root=Path(_temporary.name)
  native=root/'native';linux=root/'linux';n=fixture(native,'freebsd');l=fixture(linux,'linux')
  spec=importlib.util.spec_from_file_location('mixed_builder',T/'build-mixed-lab-index.py');builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
  W=root/'mixed';builder.build(native,linux,n['digest'],l['digest'],W)
 proof=json.loads((W/'result.json').read_text())
 return {'key':'key','known_hosts':'hosts','ssh_port':22250,'handler':'qual-linux-test','architecture':'amd64','mixed_index':{'reference':'localhost:5000/review-not-published@'+proof['root_digest'],'receipt':str(W/'result.json'),'receipt_sha256':q.sha(W/'result.json'),'layout':str(W/'oci'),'ids':{x['platform']['os']:q.image_id(x['config_digest']) for x in proof['images']},'fixture_source_sha256':q.sha(T/'workload-probe.go')}}
class Tests(unittest.TestCase):
 def test_self_contained_real_oci_graph_and_probe_cmd(self):
  pins=q.verify_mixed(config());self.assertEqual(len(pins),12)
 def test_pins_wrong_reference_id_source_and_architecture(self):
  for field in ('reference','ids','fixture_source_sha256','receipt_sha256','architecture'):
   c=config()
   if field=='architecture':c[field]='arm64'
   elif field=='reference':c['mixed_index'][field]='localhost:5000/x@sha256:'+'0'*64
   elif field=='ids':c['mixed_index'][field]['linux']='0'*64
   else:c['mixed_index'][field]='0'*64
   with self.assertRaises(ValueError):q.verify_mixed(c)
 def test_graph_validation_failure_cannot_be_bypassed_by_receipt(self):
  import oci_lab_graph
  c=config()
  with patch.object(oci_lab_graph,'verify_layout',side_effect=ValueError('rootfs diff_id mismatch')) as verify:
   with self.assertRaisesRegex(ValueError,'diff_id'):q.verify_mixed(c)
   self.assertTrue(verify.call_args.kwargs['mixed'])
 def test_receipt_and_metadata_change_during_validation_rejected(self):
  import oci_lab_graph
  for changed in ('receipt','index.json','oci-layout'):
   with self.subTest(changed=changed),tempfile.TemporaryDirectory() as d:
    root=Path(d);c=config();mixed=c['mixed_index']
    receipt=root/'receipt';receipt.write_bytes(Path(mixed['receipt']).read_bytes());mixed['receipt']=str(receipt)
    layout=root/'oci';layout.mkdir();(layout/'blobs').symlink_to(Path(mixed['layout'])/'blobs',target_is_directory=True)
    for name in ('index.json','oci-layout'):shutil.copyfile(Path(mixed['layout'])/name,layout/name)
    mixed['layout']=str(layout);original=oci_lab_graph.verify_layout
    def mutate(*args,**kwargs):
     result=original(*args,**kwargs)
     target=receipt if changed=='receipt' else layout/changed
     target.write_bytes(target.read_bytes()+b' ')
     return result
    with patch.object(oci_lab_graph,'verify_layout',side_effect=mutate):
     with self.assertRaisesRegex(ValueError,'input changed'):q.verify_mixed(c)
 def test_oversized_receipt_rejected_before_graph(self):
  with tempfile.TemporaryDirectory() as d:
   c=config();receipt=Path(d)/'receipt';receipt.write_bytes(b' '*(4*1024*1024+1));c['mixed_index']['receipt']=str(receipt);c['mixed_index']['receipt_sha256']=q.sha(receipt)
   with self.assertRaisesRegex(ValueError,'oversized'):q.verify_mixed(c)
 def test_legacy_absent_feature_no_new_requirements(self):self.assertEqual(q.verify_mixed({}),{})
 def test_create_uses_probe_override_and_preserves_shell_default(self):
  with tempfile.TemporaryDirectory() as d:
   lab=q.Lab(config(),Path(d));lab.owned_pods['p']={'config':{}}
   with patch.object(lab,'rpc',return_value={'containerId':'a'*64}) as rpc:
    lab.create('p','mixed','b'*64,command=['/probe','serve']);self.assertEqual(rpc.call_args.args[1]['config']['command'],['/probe','serve'])
    lab.create('p','legacy','b'*64);self.assertEqual(rpc.call_args.args[1]['config']['command'],['/bin/sh','-c','sleep 3600'])
 def test_batch_shell_launches_both_before_wait_and_retains_errors(self):
  with tempfile.TemporaryDirectory() as d:
   lab=q.Lab(config(),Path(d));seen=[]
   def run(command,*args,**kwargs):
    seen.append(command)
    if command.endswith(' wait'):
     subprocess.run(['sh','-n'],input=command,text=True,check=True);return b''
    if command.endswith('.status'):return b'0\n'
    if command.endswith('.err'):return b''
    return json.dumps({'response':{'imageRef':'a'*64}}).encode()
   with patch.object(lab,'run',side_effect=run):self.assertEqual(lab.mixed_pull_batch(['default','qual-linux-test'],'cross'),['a'*64]*2)
   self.assertEqual(seen[0].count(') &'),2);self.assertEqual(sum(x.endswith('.err') for x in seen),2)
 def test_batch_timeout_not_retried(self):
  with tempfile.TemporaryDirectory() as d:
   lab=q.Lab(config(),Path(d))
   with patch.object(lab,'run',side_effect=subprocess.TimeoutExpired('ssh',660)) as run:
    with self.assertRaises(subprocess.TimeoutExpired):lab.mixed_pull_batch(['a','b'],'cross')
    self.assertEqual(run.call_count,1)
 def mixed(self,wrong=False,bad_id=False):
  c=config()
  with tempfile.TemporaryDirectory() as d:
   lab=q.Lab(c,Path(d));created=[];execs=[];cleaned=[]
   def pod(name,handler):lab.owned_pods[name]={'config':{},'handler':handler};return name
   def create(pid,name,image,**kw):created.append((pid,image,kw));lab.owned_containers.add(pid);return pid
   def cleanup():cleaned.append(True);lab.owned_pods.clear();lab.owned_containers.clear()
   def rpc(name,request):
    if name=='PullImage':return {'imageRef':c['mixed_index']['ids']['linux' if request['image']['runtimeHandler']==c['handler'] else 'freebsd']}
    if name=='ContainerStatus':return {'status':{'state':'CONTAINER_RUNNING','imageId':('0'*64 if bad_id else c['mixed_index']['ids']['linux' if request['containerId']=='mixed-linux' else 'freebsd']),'imageRef':'registry.example/image@sha256:'+'f'*64}}
    if name=='ExecSync':
     execs.append(request);osname='linux' if request['containerId']=='mixed-linux' else 'freebsd'
     return {'exitCode':0,'stdout':base64.b64encode(('probe exit 0 os='+('wrong' if wrong else osname)+'\n').encode()).decode()}
    return {}
   def pulls(handlers,label):return [c['mixed_index']['ids']['linux' if h==c['handler'] else 'freebsd'] for h in handlers]
   with patch.object(lab,'pod',side_effect=pod),patch.object(lab,'create',side_effect=create),patch.object(lab,'cleanup',side_effect=cleanup),patch.object(lab,'sandbox_metadata'),patch.object(lab,'rpc',side_effect=rpc),patch.object(lab,'mixed_pull_batch',side_effect=pulls):
    if wrong or bad_id:
     with self.assertRaisesRegex(ValueError,'image ID' if bad_id else 'GOOS'):lab.mixed_qualification('default')
     self.assertNotIn('mixed-index-selection-runtime-goos-concurrent-controls',lab.report['phases'])
    else:
     lab.mixed_qualification('default');self.assertEqual(len(cleaned),2);self.assertEqual(len(created),2)
     self.assertNotEqual(created[0][1],created[1][1]);self.assertEqual(len(lab.report['mixed_index']['cases']),5)
     self.assertFalse(lab.report['mixed_index']['coalescing_observed'])
     self.assertTrue(all(x['cmd']==['/probe','exit','0'] for x in execs))
 def test_full_mixed_phase_uses_probe_and_distinct_goos(self):self.mixed()
 def test_wrong_runtime_image_id_cannot_pass(self):self.mixed(bad_id=True)
 def test_wrong_exec_goos_cannot_pass(self):self.mixed(True)
 def test_wrong_concurrent_selection_cannot_pass(self):
  with tempfile.TemporaryDirectory() as d:
   lab=q.Lab(config(),Path(d))
   with patch.object(lab,'mixed_pull_batch',return_value=['a'*64]*2):
    with self.assertRaisesRegex(ValueError,'selection'):lab.mixed_qualification('default')
 def shell(self,fail=False):
  with tempfile.TemporaryDirectory(prefix='mixed-shell-review-') as d:
   root=Path(d);lab=q.Lab(config(),root);lab.remote=d;probe=root/'probe'
   probe.write_text('#!'+sys.executable+'''
import sys,json,time
from pathlib import Path
root=Path(__file__).parent
request=json.load(sys.stdin);handler=request['request']['image']['runtimeHandler']
(root/('entered-'+handler)).write_text('started')
deadline=time.monotonic()+10
while len(list(root.glob('entered-*')))<2:
 if time.monotonic()>deadline:raise SystemExit(98)
 time.sleep(.01)
print('diagnostic '+handler,file=sys.stderr)
print(json.dumps({'response':{'imageRef':('a' if handler=='native' else 'b')*64}}))
'''+("\nif handler=='linux':raise SystemExit(17)\n" if fail else ''))
   probe.chmod(0o700)
   def local(command,data=None,timeout=660):
    return subprocess.run(['sh','-c','set -eu; '+command],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=min(timeout,20),check=True).stdout
   with patch.object(lab,'run',side_effect=local):
    if fail:
     with self.assertRaisesRegex(ValueError,'process failed'):lab.mixed_pull_batch(['native','linux'],'cross')
    else:self.assertEqual(lab.mixed_pull_batch(['native','linux'],'cross'),['a'*64,'b'*64])
   self.assertEqual((root/'mixed-cross-1.status').read_text().strip(),'17' if fail else '0')
   self.assertIn('diagnostic linux',(root/'mixed-cross-1.err').read_text())
 def test_real_shell_concurrent_barrier_and_distinct_outputs(self):self.shell()
 def test_real_shell_nonzero_child_not_hidden_by_wait(self):self.shell(True)

if __name__=='__main__':unittest.main(verbosity=2)
