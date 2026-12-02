import hashlib, importlib.util, json, tempfile, unittest, os
from pathlib import Path
from unittest.mock import patch
p=Path(__file__).with_name('cross-node-guest-inventory-candidate.py');s=importlib.util.spec_from_file_location('inv',p);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Tests(unittest.TestCase):
 def test_cri_exact_uid(self):
  items={'items':[{'id':'one','metadata':{'uid':'u1'}},{'id':'two','metadata':{'uid':'u2'}}]}
  self.assertEqual(m.sandbox_ids(items,'u1'),['one'])
  self.assertEqual(m.sandbox_ids(items,'u3'),[])
  for data in ({},{'items':[{'id':'one','metadata':{}}]},{'items':[{'metadata':{'uid':'u'}}]}):
   with self.assertRaises(RuntimeError):m.sandbox_ids(data,'u')
 def test_lease_presence_and_reject_symlinks(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);self.assertFalse(m.lease_present(p,'10.1.0.5'))
   (p/'10.1.0.5').write_text('owned');self.assertTrue(m.lease_present(p,'10.1.0.5'))
   (p/'10.1.0.5').unlink();(p/'10.1.0.5').symlink_to('/dev/null')
   with self.assertRaises(RuntimeError):m.lease_present(p,'10.1.0.5')
 def test_real_shape_image_and_sandbox_evidence(self):
  f=Path(__file__).parent/'fixtures';image=json.loads((f/'cri-image-sanitized.json').read_text());sandbox=json.loads((f/'cri-sandbox-sanitized.json').read_text())
  ref='example.invalid/probe@sha256:'+'1'*64
  self.assertEqual(m.image_evidence(image,ref,'freebsd')['os'],'freebsd')
  with self.assertRaisesRegex(RuntimeError,'platform'):m.image_evidence(image,ref,'linux')
  self.assertEqual(m.sandbox_evidence(sandbox,'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','10.1.0.3','')['runtime_handler'],'')
  with self.assertRaisesRegex(RuntimeError,'handler'):m.sandbox_evidence(sandbox,'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa','10.1.0.3','linux')
 def test_preflight_fails_closed_after_collecting_evidence(self):
  with tempfile.TemporaryDirectory() as d:
   marker=Path(d)/'marker';marker.touch();ref='example.invalid/probe@sha256:'+'1'*64
   cfg={'node':'n','marker':str(marker),'runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','crictl':'/bin/crictl','cri_timeout':10,'node_os':'FreeBSD','image_os':'freebsd','image':ref,'runtime_handler':'','runtime_class':'native','peer_cidr':'10.2.0.0/24','peer_gateway':'192.0.2.2','peer_interface':'eth0','ip_command':'/sbin/ip','route_command':'/sbin/route'}
   req={'node':'n','runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','peer_cidr':'10.2.0.0/24','mode':'preflight','image':ref,'runtime_handler':'','runtime_class':'native','runtime_class_evidence':{'name':'native','handler':'','uid':'class-uid','resourceVersion':'1'},'image_os':'freebsd'}
   image=(Path(__file__).parent/'fixtures/cri-image-sanitized.json').read_text()
   route='route to: 10.2.0.1\ndestination: 10.2.0.0\nmask: 255.255.255.0\ngateway: 192.0.2.2\ninterface: eth0\n'
   def run(a):return 'n' if a==['hostname'] else 'FreeBSD' if a==['uname','-s'] else route if '-n' in a else image
   with patch.object(m.os,'geteuid',return_value=0):
    evidence=m.handle(req,cfg,run)
    self.assertEqual(evidence['node_os'],'FreeBSD');self.assertEqual(evidence['nat_source_preservation'],'NOT_MEASURED')
    req['runtime_class_evidence']['handler']='wrong'
    with self.assertRaisesRegex(RuntimeError,'RuntimeClass evidence mismatch'):m.handle(req,cfg,run)
 def test_inspect_retains_observed_handler_but_requires_runtime_evidence(self):
  with tempfile.TemporaryDirectory() as d:
   marker=Path(d)/'marker';marker.touch();ref='example.invalid/probe@sha256:'+'1'*64;uid='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
   cfg={'node':'n','marker':str(marker),'runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','crictl':'/bin/crictl','cri_timeout':10,'node_os':'FreeBSD','image_os':'freebsd','image':ref,'runtime_handler':'','runtime_class':'native','peer_cidr':'10.2.0.0/24','peer_gateway':'192.0.2.2','peer_interface':'eth0','ip_command':'/sbin/ip','route_command':'/sbin/route'}
   req={'node':'n','runtime_endpoint':'unix:///cri','mode':'inspect','image':ref,'runtime_handler':'','runtime_class':'native','runtime_class_evidence':{'name':'native','handler':'','uid':'class-uid','resourceVersion':'1'},'image_os':'freebsd','pod_uid':uid,'pod_ip':'10.1.0.3'}
   f=Path(__file__).parent/'fixtures';image=(f/'cri-image-sanitized.json').read_text();sandbox=(f/'cri-sandbox-sanitized.json').read_text()
   root=Path(d)/'root';root.mkdir();(root/'probe').write_bytes(b'http');(root/'udp-probe').write_bytes(b'udp')
   req['http_sha256']=hashlib.sha256(b'http').hexdigest();req['udp_sha256']=hashlib.sha256(b'udp').hexdigest()
   fixture=json.loads((f/'cri-container-sanitized.json').read_text())
   def run(a):
    if a==['hostname']:return 'n'
    if a==['uname','-s']:return 'FreeBSD'
    if 'inspecti' in a:return image
    if 'pods' in a:return json.dumps({'items':[{'id':'sandbox-id','metadata':{'uid':uid}}]})
    if 'inspectp' in a:return sandbox
    if 'ps' in a:return json.dumps({'containers':[{'id':'id-http'},{'id':'id-udp'}]})
    if 'inspect' in a:
     name=a[-1].split('-')[-1];obj=json.loads(json.dumps(fixture));obj['status']['id']=a[-1];obj['status']['metadata']['name']=name;obj['info']['sandboxID']='sandbox-id';obj['info']['runtimeSpec']['root']['path']=str(root);return json.dumps(obj)
    raise AssertionError(a)
   with patch.object(m.os,'geteuid',return_value=0):
    evidence=m.handle(req,cfg,run)
    self.assertEqual(evidence['sandbox_id'],'sandbox-id');self.assertEqual(evidence['containers']['http']['binary_sha256'],req['http_sha256']);self.assertIn('loaded executable pages not measured',evidence['binary_measurement'])
 def test_default_freebsd_inspect_records_configured_default_scope(self):
  with tempfile.TemporaryDirectory() as d:
   marker=Path(d)/'marker';marker.touch();ref='example.invalid/probe@sha256:'+'1'*64;uid='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
   cfg={'node':'n','marker':str(marker),'runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','crictl':'/bin/crictl','cri_timeout':10,'node_os':'FreeBSD','image_os':'freebsd','image':ref,'runtime_handler':'','runtime_class':None,'peer_cidr':'10.2.0.0/24','peer_gateway':'192.0.2.2','peer_interface':'eth0','ip_command':'/sbin/ip','route_command':'/sbin/route'}
   req={'node':'n','runtime_endpoint':'unix:///cri','mode':'inspect','image':ref,'runtime_handler':'','runtime_class':None,'runtime_class_evidence':{'mode':'default-freebsd'},'image_os':'freebsd','pod_uid':uid,'pod_ip':'10.1.0.3'}
   f=Path(__file__).parent/'fixtures';image=(f/'cri-image-sanitized.json').read_text();sandbox=(f/'cri-sandbox-sanitized.json').read_text()
   root=Path(d)/'root';root.mkdir();(root/'probe').write_bytes(b'http');(root/'udp-probe').write_bytes(b'udp')
   req['http_sha256']=hashlib.sha256(b'http').hexdigest();req['udp_sha256']=hashlib.sha256(b'udp').hexdigest()
   fixture=json.loads((f/'cri-container-sanitized.json').read_text())
   req['default_runtime_evidence']={'default_runtime_name':'ocijail','runtime_path':'/usr/local/bin/ocijail'}
   def run(a):
    if a==['hostname']:return 'n'
    if a==['uname','-s']:return 'FreeBSD'
    if 'info' in a:return (f/'cri-crio-info-sanitized.json').read_text()
    if 'inspecti' in a:return image
    if 'pods' in a:return json.dumps({'items':[{'id':'sandbox-id','metadata':{'uid':uid}}]})
    if 'inspectp' in a:return sandbox
    if 'ps' in a:return json.dumps({'containers':[{'id':'id-http'},{'id':'id-udp'}]})
    if 'inspect' in a:
     name=a[-1].split('-')[-1];obj=json.loads(json.dumps(fixture));obj['status']['id']=a[-1];obj['status']['metadata']['name']=name;obj['info']['sandboxID']='sandbox-id';obj['info']['runtimeSpec']['root']['path']=str(root);return json.dumps(obj)
    raise AssertionError(a)
   with patch.object(m.os,'geteuid',return_value=0):
    evidence=m.handle(req,cfg,run)
    self.assertEqual(evidence['sandbox_id'],'sandbox-id');self.assertEqual(evidence['containers']['http']['binary_sha256'],req['http_sha256']);self.assertIn('loaded executable pages not measured',evidence['binary_measurement']);self.assertIn('actual executed runtime binary not independently observed',evidence['handler_evidence']);self.assertTrue(evidence['handler_selection_verified']);self.assertNotIn('handler_verified',evidence)
 def test_root_hash_rejects_symlink_and_container_identity(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'probe').symlink_to('/etc/passwd')
   with self.assertRaises(OSError):m.hash_root_file(str(root),'probe')
  f=Path(__file__).parent/'fixtures/cri-container-sanitized.json';container=json.loads(f.read_text());container['status']['metadata']['name']='http'
  with self.assertRaisesRegex(RuntimeError,'image ID'):m.container_evidence(container,container['status']['id'],container['info']['sandboxID'],'f'*64,'http')
 def test_bsd_route_retained_shape(self):
  output='   route to: 10.246.0.1\ndestination: 10.246.0.0\n       mask: 255.255.255.0\n    gateway: 172.30.57.1\n        fib: 0\n  interface: vtnet1\n'
  self.assertEqual(m.bsd_route_evidence(output,'10.246.0.0/24','172.30.57.1','vtnet1')['interface'],'vtnet1')
  with self.assertRaises(RuntimeError):m.bsd_route_evidence(output.replace('255.255.255.0','255.255.0.0'),'10.246.0.0/24','172.30.57.1','vtnet1')
  with self.assertRaises(RuntimeError):m.bsd_route_evidence(output+'gateway: 1.2.3.4\n','10.246.0.0/24','172.30.57.1','vtnet1')
 def test_default_containerd_runtime_from_effective_info(self):
  d={'config':{'containerd':{'defaultRuntimeName':'runc','runtimes':{'runc':{'runtimeType':'io.containerd.runc.v2'}}}},'runtimeHandlers':[{'name':'runc'}]}
  self.assertEqual(m.default_runtime_evidence(d),{'default_runtime_name':'runc','runtime_type':'io.containerd.runc.v2'})
  self.assertEqual(m.verify_default_sandbox({'info':{'runtimeType':'io.containerd.runc.v2'}},{'runtime_type':'io.containerd.runc.v2'}),'io.containerd.runc.v2')
  with self.assertRaisesRegex(RuntimeError,'sandbox runtime type'):m.verify_default_sandbox({'info':{'runtimeType':'different'}},{'runtime_type':'io.containerd.runc.v2'})
  m.verify_default_unchanged({'runtime_type':'runc'},{'runtime_type':'runc'})
  with self.assertRaisesRegex(RuntimeError,'runtime changed'):m.verify_default_unchanged({'runtime_type':'a'},{'runtime_type':'b'})
  d['runtimeHandlers']=[]
  with self.assertRaisesRegex(RuntimeError,'not advertised'):m.default_runtime_evidence(d)
 def test_default_linux_preflight_full_path(self):
  with tempfile.TemporaryDirectory() as d:
   marker=Path(d)/'marker';marker.touch();ref='example.invalid/probe@sha256:'+'1'*64
   cfg={'node':'n','marker':str(marker),'runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','crictl':'/bin/crictl','cri_timeout':10,'node_os':'Linux','image_os':'linux','image':ref,'runtime_handler':'','runtime_class':None,'peer_cidr':'10.2.0.0/24','peer_gateway':'192.0.2.2','peer_interface':'eth0','ip_command':'/sbin/ip','route_command':'/sbin/route'}
   req={'node':'n','runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','peer_cidr':'10.2.0.0/24','mode':'preflight','image':ref,'runtime_handler':'','runtime_class':None,'runtime_class_evidence':{'mode':'default-linux'},'image_os':'linux'}
   f=Path(__file__).parent/'fixtures'
   def run(a):
    if a==['hostname']:return 'n'
    if a==['uname','-s']:return 'Linux'
    if 'info' in a:return (f/'cri-containerd-info-sanitized.json').read_text()
    if 'inspecti' in a:return (f/'cri-containerd-image-sanitized.json').read_text()
    if 'show' in a:return json.dumps([{'dst':'10.2.0.0/24','gateway':'192.0.2.2','dev':'eth0'}])
    if 'get' in a:return json.dumps([{'gateway':'192.0.2.2','dev':'eth0'}])
    raise AssertionError(a)
   with patch.object(m.os,'geteuid',return_value=0):
    result=m.handle(req,cfg,run);self.assertEqual(result['default_runtime']['default_runtime_name'],'runc');self.assertEqual(result['nat_source_preservation'],'NOT_MEASURED')
    req['runtime_handler']='unverified'
    with self.assertRaisesRegex(RuntimeError,'runtime class'):m.handle(req,cfg,run)
 def test_default_freebsd_runtime_from_real_info_shape(self):
  f=Path(__file__).parent/'fixtures/cri-crio-info-sanitized.json';d=json.loads(f.read_text())
  self.assertEqual(m.default_runtime_evidence(d,'FreeBSD'),{'default_runtime_name':'ocijail','runtime_path':'/usr/local/bin/ocijail'})
  d['config']['crio']['DefaultRuntime']='other'
  with self.assertRaisesRegex(RuntimeError,'not ocijail'):m.default_runtime_evidence(d,'FreeBSD')
  d=json.loads(f.read_text());d['runtimeHandlers']=[]
  with self.assertRaisesRegex(RuntimeError,'not advertised'):m.default_runtime_evidence(d,'FreeBSD')
 def test_default_freebsd_preflight_full_path(self):
  with tempfile.TemporaryDirectory() as d:
   marker=Path(d)/'marker';marker.touch();ref='example.invalid/probe@sha256:'+'1'*64
   cfg={'node':'n','marker':str(marker),'runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','crictl':'/bin/crictl','cri_timeout':10,'node_os':'FreeBSD','image_os':'freebsd','image':ref,'runtime_handler':'','runtime_class':None,'peer_cidr':'10.2.0.0/24','peer_gateway':'192.0.2.2','peer_interface':'eth0','ip_command':'/sbin/ip','route_command':'/sbin/route'}
   req={'node':'n','runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','peer_cidr':'10.2.0.0/24','mode':'preflight','image':ref,'runtime_handler':'','runtime_class':None,'runtime_class_evidence':{'mode':'default-freebsd'},'image_os':'freebsd'}
   f=Path(__file__).parent/'fixtures';route='route to: 10.2.0.1\ndestination: 10.2.0.0\nmask: 255.255.255.0\ngateway: 192.0.2.2\ninterface: eth0\n'
   def run(a):
    if a==['hostname']:return 'n'
    if a==['uname','-s']:return 'FreeBSD'
    if 'info' in a:return (f/'cri-crio-info-sanitized.json').read_text()
    if 'inspecti' in a:return (f/'cri-image-sanitized.json').read_text()
    if '-n' in a:return route
    raise AssertionError(a)
   with patch.object(m.os,'geteuid',return_value=0):
    result=m.handle(req,cfg,run);self.assertEqual(result['default_runtime']['default_runtime_name'],'ocijail');self.assertEqual(result['nat_source_preservation'],'NOT_MEASURED')
 def test_linux_route_requires_exact_and_lookup(self):
  exact=[{'dst':'10.2.0.0/24','gateway':'192.0.2.2','dev':'eth0'}];lookup=[{'dst':'10.2.0.1','gateway':'192.0.2.2','dev':'eth0'}]
  self.assertEqual(m.linux_route_evidence(exact,lookup,'10.2.0.0/24','192.0.2.2','eth0')['sample_destination'],'10.2.0.1')
  for bad in ([],[{'dst':'10.2.0.0/24','gateway':'192.0.2.3','dev':'eth0'}]):
   with self.assertRaises(RuntimeError):m.linux_route_evidence(bad,lookup,'10.2.0.0/24','192.0.2.2','eth0')
  with self.assertRaises(RuntimeError):m.linux_route_evidence(exact,[],'10.2.0.0/24','192.0.2.2','eth0')
 def test_containerd_image_inspect_shape(self):
  image=json.loads((Path(__file__).parent/'fixtures/cri-containerd-image-sanitized.json').read_text())
  ref='example.invalid/probe@sha256:'+'1'*64
  self.assertEqual(m.image_evidence(image,ref,'linux')['os'],'linux')
  with self.assertRaises(RuntimeError):m.image_evidence(image,ref,'freebsd')
 def test_containerd_inspect_shape_uses_exact_image_ref_and_proc_root(self):
  data=json.loads((Path(__file__).parent/'fixtures/cri-containerd-container-sanitized.json').read_text());ref=data['status']['imageRef']
  out=m.container_evidence(data,'container-id','sandbox-id','a'*64,'http','Linux',ref)
  self.assertEqual(out['root_source'],'linux-proc-pid-root');self.assertIsNone(out['image_id'])
  with self.assertRaisesRegex(RuntimeError,'image reference'):m.container_evidence(data,'container-id','sandbox-id','a'*64,'http','Linux','other')
  with self.assertRaisesRegex(RuntimeError,'image reference'):m.container_evidence(data,'container-id','sandbox-id','a'*64,'http','FreeBSD',ref)
 def test_proc_stat_handles_parenthesis_in_process_name(self):
  from unittest.mock import patch
  stat='123 (name with ) bracket) S '+' '.join(['0']*18+['12345'])
  with patch.object(m.Path,'read_text',return_value=stat):self.assertEqual(m.proc_start(123),'12345')
 def test_cleanup_identity_and_lease(self):
  with tempfile.TemporaryDirectory() as d:
   marker=Path(d)/'marker';marker.touch();leases=Path(d)/'leases';leases.mkdir()
   cfg={'node':'n','marker':str(marker),'runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','crictl':'/bin/crictl','cri_timeout':10,'lease_dir':str(leases)}
   req={'node':'n','runtime_endpoint':'unix:///cri','pod_cidr':'10.1.0.0/24','pod_uid':'a'*36,'pod_ip':'10.1.0.3','mode':'cleanup'}
   def run(a):return 'n' if a==['hostname'] else '{"items":[]}'
   with patch.object(m.os,'geteuid',return_value=0):
    result=m.handle(req,cfg,run);self.assertFalse(result['lease_exists']);self.assertEqual(result['sandboxes'],[])
    req['pod_ip']='10.2.0.3'
    with self.assertRaisesRegex(RuntimeError,'outside'):m.handle(req,cfg,run)
if __name__=='__main__':unittest.main()
