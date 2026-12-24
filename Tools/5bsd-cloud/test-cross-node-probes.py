import ast, contextlib, copy, io, ipaddress, json, shlex, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).with_name('check-cross-node-probes.py').read_text().replace("is_relative_to('/usr/obj')", "is_relative_to('/tmp')")

class Fake:
 def __init__(self, fault):
  self.fault=fault; self.services={}; self.deleted=[]; self.marker=''; self.source=''; self.target=''; self.executed=False
 def __call__(self, args, input=None, **kw):
  if '-O' in args: return subprocess.CompletedProcess(args,0,'','')
  cmd=shlex.split(args[-1]); out=''; code=0
  if cmd[0]=='test': pass
  elif 'create' in cmd:
   obj=json.loads(input); name=obj['metadata']['name']; obj['metadata']['uid']='uid-'+name; obj['metadata']['namespace']='pf-worker-test'; obj['spec']['clusterIP']='10.96.0.'+str(len(self.services)+1); self.services[name]=obj; out=json.dumps(obj)
  elif 'endpointslices' in cmd:
   name=cmd[cmd.index('-l')+1].split('=')[1].replace('-cross-qualification',''); out=json.dumps({'apiVersion':'discovery.k8s.io/v1','kind':'EndpointSliceList','items':[{'apiVersion':'discovery.k8s.io/v1','kind':'EndpointSlice','metadata':{'namespace':'pf-worker-test','labels':{'kubernetes.io/service-name':name+'-cross-qualification'},'ownerReferences':[{'controller':True,'apiVersion':'v1','kind':'Service','uid':'uid-'+name+'-cross-qualification'}]},'addressType':'IPv4','ports':[{'protocol':'TCP','port':8080}],'endpoints':[{'conditions':{'ready':True},'addresses':[self.ip(name)],'targetRef':{'kind':'Pod','namespace':'pf-worker-test','name':name,'uid':'pod-'+name}}]}]})
  elif 'pod' in cmd and 'get' in cmd:
   name=cmd[cmd.index('pod')+1]; node='5bsd-pf-worker' if name!='linux-cp-probe' else 'linux-matching-cp'; node='wrong' if self.fault=='node' else node
   out=json.dumps({'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'pf-worker-test','uid':('replacement' if self.fault=='pod-replaced' and self.executed else 'pod-'+name)},'spec':{'nodeName':node},'status':{'podIP':self.ip(name),'conditions':[{'type':'Ready','status':'False' if self.fault=='ready' else 'True'}]}})
  elif 'exec' in cmd:
   self.executed=True
   self.source=cmd[cmd.index('exec')+1]; url=cmd[-1]; self.marker=url.rsplit('/',1)[1]; addr=url.split('/')[2].split(':')[0]
   self.target=next((n for n in ('native-probe','linux-probe','linux-cp-probe') if self.ip(n)==addr),None)
   if self.target is None:
    self.target=next(n.replace('-cross-qualification','') for n,s in self.services.items() if s['spec']['clusterIP']==addr)
   out=json.dumps({'os': 'invalid' if self.fault=='identity' else ('freebsd' if self.target=='native-probe' else 'linux'),'uid':1000})
  elif 'logs' in cmd:
   peer='192.0.2.8' if self.fault=='peer' else self.ip(self.source)
   out='' if self.fault=='log' else 'request path=/'+self.marker+' peer='+peer+':42\n'
  elif 'get' in cmd and 'service' in cmd:
   name=cmd[cmd.index('service')+1]; obj=self.services.get(name)
   if obj and self.fault=='uid': obj=dict(obj, metadata=dict(obj['metadata'],uid='other'))
   if obj and self.fault=='service-ip' and self.executed: obj=dict(obj, spec=dict(obj['spec'],clusterIP='10.96.9.9'))
   out=json.dumps(obj) if obj else ''
  elif 'delete' in cmd:
   name=next(x for x in cmd if x.startswith('--raw=')).rsplit('/',1)[1]; uid=json.loads(input)['preconditions']['uid']
   if self.fault=='race': self.services[name]['metadata']['uid']='replacement'
   if self.services[name]['metadata']['uid'] != uid: code=1
   else: self.deleted.append(name); del self.services[name]
  else: raise AssertionError(cmd)
  return subprocess.CompletedProcess(args,code,out,'rejected' if code else '')
 @staticmethod
 def ip(name): return {'native-probe':'10.1.0.2','linux-probe':'10.1.0.3','linux-cp-probe':'10.1.1.2'}[name]

def run(fault, optimize):
 fake=Fake(fault)
 with tempfile.TemporaryDirectory(dir='/tmp') as d:
  cp=Path(d)/'cp'; cp.mkdir(); work=Path(d)/'work'
  with patch.object(sys,'argv',['runner','--control-plane',str(cp),'--work',str(work)]), patch('subprocess.run',fake), contextlib.redirect_stdout(io.StringIO()):
   try: exec(compile(SOURCE,str(Path(__file__).with_name('check-cross-node-probes.py')),'exec',optimize=optimize),{'__name__':'__main__','__file__':str(Path(__file__).with_name('check-cross-node-probes.py'))})
   except SystemExit: pass
  return json.loads((work/'result.json').read_text()), fake

class Guards(unittest.TestCase):
 def test_valid_and_adversarial(self):
  for optimize in (0,2):
   with self.subTest(optimize=optimize, fault='none'):
    result,fake=run(None,optimize); self.assertEqual(result['result'],'PASS'); self.assertEqual(len(fake.deleted),3)
   for fault in ('node','ready','identity','peer','log','uid','race','pod-replaced','service-ip'):
    with self.subTest(optimize=optimize,fault=fault):
     result,fake=run(fault,optimize); self.assertEqual(result['result'],'FAIL')
     if fault in ('uid','race'): self.assertFalse(fake.deleted)
class IdentityAndEndpointGuards(unittest.TestCase):
 def setUp(self):
  module=ast.parse(SOURCE); nodes=[x for x in module.body if isinstance(x,ast.FunctionDef) and x.name in ('valid_probe','endpoint_matches','valid_service')]
  self.helpers={'ipaddress':ipaddress};exec(compile(ast.Module(body=nodes,type_ignores=[]),'helpers.py','exec'),self.helpers)
  self.pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':'p','namespace':'ns','uid':'uid'},'spec':{'nodeName':'n'},'status':{'podIP':'10.1.0.2','conditions':[{'type':'Ready','status':'True'}]}}
  self.service={'metadata':{'name':'svc','uid':'svcid'}}
  self.slices={'apiVersion':'discovery.k8s.io/v1','kind':'EndpointSliceList','items':[{'apiVersion':'discovery.k8s.io/v1','kind':'EndpointSlice','metadata':{'namespace':'ns','labels':{'kubernetes.io/service-name':'svc'},'ownerReferences':[{'controller':True,'apiVersion':'v1','kind':'Service','uid':'svcid'}]},'addressType':'IPv4','ports':[{'protocol':'TCP','port':8080}],'endpoints':[{'conditions':{'ready':True},'addresses':['10.1.0.2'],'targetRef':{'kind':'Pod','namespace':'ns','name':'p','uid':'uid'}}]}]}
 def test_pod_changes_and_duplicate_ready(self):
  valid=self.helpers['valid_probe']; valid(self.pod,'p','n','ns')
  for mutate in ('uid','ip','ipv6','node','deleting','duplicate'):
   pod=copy.deepcopy(self.pod)
   if mutate=='uid': pod['metadata']['uid']='other'
   elif mutate=='ip': pod['status']['podIP']='10.1.0.3'
   elif mutate=='ipv6': pod['status']['podIP']='2001:db8::1'
   elif mutate=='node': pod['spec']['nodeName']='other'
   elif mutate=='deleting': pod['metadata']['deletionTimestamp']='2026-01-01T00:00:00Z'
   else: pod['status']['conditions'].append({'type':'Ready','status':'False'})
   with self.subTest(mutate=mutate),self.assertRaises(RuntimeError): valid(pod,'p','n','ns',self.pod)
 def test_endpoint_list_and_reference(self):
  check=self.helpers['endpoint_matches'];self.assertTrue(check(self.slices,self.pod,self.service,'ns'))
  for mutate in ('kind','api','continue','uid','name','namespace','kindref','ready','ip','extra','terminating','not-serving','owner','address-type','port','slice-deleting'):
   data=copy.deepcopy(self.slices); ep=data['items'][0]['endpoints'][0]
   if mutate=='kind': data['kind']='List'
   elif mutate=='api': data['apiVersion']='v1'
   elif mutate=='continue': data['metadata']={'continue':'next'}
   elif mutate in ('uid','name','namespace'): ep['targetRef'][mutate]='other'
   elif mutate=='kindref': ep['targetRef']['kind']='Service'
   elif mutate=='ready': ep['conditions']['ready']=False
   elif mutate=='ip': ep['addresses']=['10.1.0.3']
   elif mutate=='terminating': ep['conditions']['terminating']=True
   elif mutate=='not-serving': ep['conditions']['serving']=False
   elif mutate=='owner': data['items'][0]['metadata']['ownerReferences'][0]['uid']='other'
   elif mutate=='address-type': data['items'][0]['addressType']='IPv6'
   elif mutate=='port': data['items'][0]['ports'][0]['port']=9999
   elif mutate=='slice-deleting': data['items'][0]['metadata']['deletionTimestamp']='2026-01-01T00:00:00Z'
   else: data['items'][0]['endpoints'].append(copy.deepcopy(ep))
   with self.subTest(mutate=mutate):self.assertFalse(check(data,self.pod,self.service,'ns'))

 def test_service_identity_and_configuration(self):
  check=self.helpers['valid_service']
  service={'apiVersion':'v1','kind':'Service','metadata':{'name':'svc','namespace':'ns','uid':'id'},'spec':{'clusterIP':'10.96.0.1','selector':{'app':'p'},'ports':[{'port':80,'targetPort':8080,'protocol':'TCP'}]}}
  check(service,'svc','ns',service)
  for mutation in ('deleting','uid','ip','selector','port'):
   current=copy.deepcopy(service)
   if mutation=='deleting': current['metadata']['deletionTimestamp']='2026-01-01T00:00:00Z'
   elif mutation=='uid': current['metadata']['uid']='new'
   elif mutation=='ip': current['spec']['clusterIP']='10.96.0.2'
   elif mutation=='selector': current['spec']['selector']={'app':'other'}
   else: current['spec']['ports'][0]['targetPort']=8081
   with self.subTest(mutation=mutation),self.assertRaises(RuntimeError): check(current,'svc','ns',service)

if __name__=='__main__': unittest.main()
