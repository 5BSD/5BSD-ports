#!/usr/bin/env python3.12
"""Offline lifecycle orchestration/ownership tests; never opens SSH/PF/network."""
import copy
import importlib.util
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('lifecycle',Path(__file__).with_name('check-udp-service-lifecycle-lab.py'))
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def args(path):
 return SimpleNamespace(work=path,kubeconfig='/scoped',control_plane=path,worker=path,worker_key=path/'key',cp_port=22245,worker_port=22247,probe_timeout=10,command_timeout=180,converge_timeout=180,state_collector='/tmp/5bsd-pf-state-test/collector')

def fixture():
 return {'namespace':'test','port':5353,'source_port':41000}

class FakeFlow:
 def __init__(self,lab,port):self.lab,self.port=lab,port
 def stage(self,*values):self.lab.trace.append(('stage',self.port,*values))
 def probe(self,label,expect,tag=None):
  self.lab.trace.append(('probe',self.port,label,expect,tag))
  return {'result':'FAIL' if self.lab.stale and label.startswith('deleted') else 'PASS'}
 def finish(self):return {'result':'PASS'}

class Sequence(m.LifecycleLab):
 def __init__(self,path):
  super().__init__(args(path),fixture());self.trace=[];self.stale=False;self.control_error=False
 def start_tcp_control(self):self.trace.append(('tcp-start',))
 def preflight(self):pass
 def provision(self):self.destination=self.cluster_ip='10.96.1.2';self.udp_port=5353
 def converge(self,role):self.trace.append(('converge',role))
 def new_client(self,destination,port):return port
 def start_flow(self,client,tag='A'):self.trace.append(('start',client,tag));return FakeFlow(self,client)
 def phase(self,label,flow,*unused):self.report['phases'].append({'phase':label,'result':'PASS'})
 def state_snapshot(self,label,baseline=None,source_port=None,backend_role='backend_a'):
  self.trace.append(('snapshot',label,source_port,backend_role));return {'label':label}
 def retained_snapshot(self,label,baseline,source_port=None,backend_role='backend_a'):return self.state_snapshot(label,source_port=source_port,backend_role=backend_role)
 def set_endpoint_conditions(self,entries):self.trace.append(('conditions',entries))
 def rules(self,label):return ''
 def set_endpoint(self,role):self.trace.append(('endpoint',role))
 def delete_service(self):self.trace.append(('delete',));self.service_absent=True
 def recreate_service(self):self.trace.append(('recreate',));self.service_absent=False
 def controls(self,*a):
  self.trace.append(('controls',*a))
  if self.control_error:raise RuntimeError('control failed')
 def fresh(self,*a):self.trace.append(('fresh',*a));return {'result':'PASS'}
 def observe_late_traffic(self,flows,port_base):self.trace.append(('late-observation',len(flows)))
 def cleanup(self):self.trace.append(('cleanup',))
 def run(self):
  counts=iter(range(100))
  with patch.object(m.base,'drop_packets',lambda *a:next(counts)):return super().run()

class APILab(m.LifecycleLab):
 def __init__(self,path):
  super().__init__(args(path),fixture());self.current=None;self.calls=[];self.after_delete=None
 def get(self,*args):return copy.deepcopy(self.current)
 def api(self,argv,data=None,label=None):
  self.calls.append((argv,data));self.current=self.after_delete

class Tests(unittest.TestCase):
 def setUp(self):self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)
 def tearDown(self):self.temp.cleanup()
 def test_full_lifecycle_keeps_two_tuples_across_delete_recreate(self):
  lab=Sequence(self.path);r=lab.run()
  self.assertEqual(r['result'],'PASS');self.assertEqual(r['fix_acceptance'],'TRAFFIC_PASS_NATIVE_ACK_SEPARATE');self.assertFalse(r['state_invalidation_verified'])
  self.assertEqual([x for x in lab.trace if x[0]=='start'],[('start',41000,'A'),('start',41100,'A')])
  self.assertEqual([p['phase'] for p in r['phases']],['A','empty','deleted','recreated-B-old','recreated-B-new','unready-serving','nonserving-old','nonserving-new'])
  self.assertLess(lab.trace.index(('delete',)),lab.trace.index(('recreate',)))
  self.assertEqual([x[1] for x in lab.trace if x[0]=='probe' and x[2].startswith('deleted')],[41000,41100])
  self.assertEqual([(x[2],x[3]) for x in lab.trace if x[0]=='snapshot' and x[1].startswith('deleted')],[(41000,'backend_a'),(41100,'backend_a')])
  self.assertEqual(lab.trace[-1],('cleanup',))
 def test_missing_expected_reply_after_deletion_is_failure(self):
  lab=Sequence(self.path);lab.stale=True;r=lab.run();self.assertEqual(r['result'],'FAIL');self.assertEqual(r['phases'][2]['result'],'FAIL')
 def test_timeout_without_controls_cannot_pass(self):
  lab=Sequence(self.path);lab.control_error=True;r=lab.run();self.assertEqual(r['result'],'FAIL');self.assertIn('control failed',r['error'])
 def owned(self,lab):
  return {'resource':'service','name':'owned','uid':'old','metadata':{'uid':'old','labels':{m.base.RUN_LABEL:lab.run_id}}}
 def test_delete_uid_precondition_and_observed_absence(self):
  lab=APILab(self.path);record=self.owned(lab);lab.current=record
  lab.delete_owned(record)
  self.assertEqual(lab.calls[0][1]['preconditions'],{'uid':'old'})
  self.assertEqual(record['lifecycle_deleted_uid'],'old')
 def test_delete_rejects_foreign_label_or_uid_before_mutation(self):
  for change in ('uid','label'):
   lab=APILab(self.path);record=self.owned(lab);lab.current=copy.deepcopy(record)
   if change=='uid':lab.current['metadata']['uid']='foreign'
   else:lab.current['metadata']['labels'][m.base.RUN_LABEL]='foreign'
   with self.assertRaises(RuntimeError):lab.delete_owned(record)
   self.assertFalse(lab.calls);self.assertNotIn('lifecycle_deleted_uid',record)
 def test_replacement_during_delete_never_retires_record(self):
  lab=APILab(self.path);record=self.owned(lab);lab.current=record;lab.after_delete=copy.deepcopy(record);lab.after_delete['metadata']['uid']='new'
  with self.assertRaisesRegex(RuntimeError,'replacement'):lab.delete_owned(record)
  self.assertNotIn('lifecycle_deleted_uid',record)
 def test_cleanup_omits_only_confirmed_old_uid_not_replacement(self):
  lab=APILab(self.path);old={'name':'same','uid':'old','lifecycle_deleted_uid':'old'};new={'name':'same','uid':'new'};uncertain={'name':'uncertain','uid':None}
  lab.objects=[old,new,uncertain];seen=[]
  with patch.object(m.base.Lab,'cleanup',lambda self:seen.extend(self.objects)):lab.cleanup()
  self.assertEqual(seen,[new,uncertain]);self.assertEqual(lab.objects,[old,new,uncertain])
 def test_recreation_requires_same_frontend_and_new_uid(self):
  for returned_uid,returned_ip,success in [('new','10.96.1.2',True),('old','10.96.1.2',False),('new','10.96.1.3',False)]:
   lab=Sequence(self.path);lab.name='same';lab.cluster_ip=lab.destination='10.96.1.2';lab.old_service={'uid':'old','intent':{'metadata':{'name':'same'},'spec':{'type':'ClusterIP','ports':[{'name':x.lower(),'protocol':x,'port':5353,'targetPort':5353} for x in ('UDP','TCP')]}}}
   lab.report['lifecycle']=[];sent=[]
   def create(resource,obj):
    sent.append(copy.deepcopy(obj));created=copy.deepcopy(obj)
    if resource=='service':created['spec']['clusterIP']=returned_ip
    return {'uid':returned_uid,'created':created}
   lab.create=create;lab.backend=lambda role:{'addresses':['10.244.1.2']}
   if success:
    m.LifecycleLab.recreate_service(lab)
    self.assertEqual(sent[0]['spec']['clusterIP'],'10.96.1.2');self.assertEqual(lab.report['lifecycle'][0]['old_uid'],'old');self.assertEqual(lab.report['lifecycle'][0]['new_uid'],'new')
   else:
    with self.assertRaises(RuntimeError):m.LifecycleLab.recreate_service(lab)
 def test_late_observation_is_bounded_and_not_kernel_creation_proof(self):
  lab=Sequence(self.path);clock=[0.0];flows=[FakeFlow(lab,41000),FakeFlow(lab,41100)]
  def sleep(seconds):clock[0]+=seconds
  with patch.object(m.time,'monotonic',lambda:clock[0]),patch.object(m.time,'sleep',sleep):
   m.LifecycleLab.observe_late_traffic(lab,flows,41070)
  result=lab.report['phases'][-1]
  self.assertEqual(result['result'],'PASS');self.assertEqual(result['rounds'],7);self.assertEqual(clock[0],70)
  self.assertFalse(result['deterministic_old_rule_creation']);self.assertFalse(result['state_invalidation_verified'])
 def test_persistent_tcp_failure_cannot_be_hidden_by_udp_success(self):
  lab=Sequence(self.path)
  class TCP:
   def finish(self):return {'result':'FAIL','error':'connection lost'}
  lab.start_tcp_control=lambda:setattr(lab,'tcp_flow',TCP())
  report=lab.run()
  self.assertEqual(report['result'],'FAIL');self.assertEqual(report['persistent_tcp_flow']['result'],'FAIL');self.assertEqual(lab.trace[-1],('cleanup',))
 def test_each_udp_snapshot_requires_tcp_identity_checkpoint(self):
  lab=APILab(self.path);calls=[];lab.tcp_checkpoint=lambda label:calls.append(label)
  with patch.object(m.base.Lab,'state_snapshot',return_value={'observed':True}):
   self.assertEqual(lab.state_snapshot('deleted-converged',None,source_port=41100),{'observed':True})
  self.assertEqual(calls,['deleted-converged'])
 def test_wrong_service_mode_rejected_before_live_preflight(self):
  lab=APILab(self.path);lab.service_type='NodePort'
  with patch.object(m.base.Lab,'preflight',side_effect=AssertionError('must not call')):
   with self.assertRaisesRegex(RuntimeError,'ClusterIP'):lab.preflight()
 def test_collector_required_before_live_preflight(self):
  lab=APILab(self.path);lab.args.state_collector=None
  with patch.object(m.base.Lab,'preflight',side_effect=AssertionError('must not call')):
   with self.assertRaisesRegex(RuntimeError,'typed collector'):lab.preflight()

class PolicyTests(unittest.TestCase):
 def test_retained_flow_oracle_rejects_wrong_backend_and_timeout(self):
  for observed in ('A','B',None):
   with self.subTest(observed=observed), tempfile.TemporaryDirectory() as tmp:
    lab=Sequence(Path(tmp));lab.provision();lab.service_absent=True
    class Flow:
     def probe(self,label,expect,tag):
      self.expect,self.tag=expect,tag
      return {'result':'PASS' if expect=='reply' and observed==tag else 'FAIL'}
    flow=Flow();lab.retained_phase('deleted',[flow],'A','timeout',None,41200)
    self.assertEqual((flow.expect,flow.tag),('reply','A'))
    self.assertEqual(lab.report['phases'][-1]['result'],'PASS' if observed=='A' else 'FAIL')
 def test_fresh_empty_reply_and_missing_drop_evidence_fail(self):
  for fresh_ok,counter_increases in ((False,True),(True,False),(True,True)):
   with tempfile.TemporaryDirectory() as tmp:
    lab=Sequence(Path(tmp));lab.provision();lab.fresh=lambda *a:{'result':'PASS' if fresh_ok else 'FAIL'}
    counts=iter([1,2 if counter_increases else 1])
    with patch.object(m.base,'drop_packets',lambda *a:next(counts)):
     lab.retained_phase('empty',[FakeFlow(lab,41000)],'A','timeout',None,41200)
    self.assertEqual(lab.report['phases'][-1]['result'],'PASS' if fresh_ok and counter_increases else 'FAIL')
 def test_endpoint_serving_flags_and_uid_version_preconditions(self):
  with tempfile.TemporaryDirectory() as tmp:
   lab=APILab(Path(tmp));lab.udp={'name':'udp','uid':'owned'}
   lab.current={'metadata':{'uid':'owned','resourceVersion':'42','labels':{m.base.RUN_LABEL:lab.run_id}}}
   lab.backend=lambda role:{'addresses':[role],'conditions':{'ready':True}}
   entries=[('backend_b',False,True),('backend_a',True,True)]
   lab.set_endpoint_conditions(entries)
   import json
   argv=lab.calls[-1][0];operations=json.loads(argv[argv.index('-p')+1])
   self.assertEqual(operations[:2],[{'op':'test','path':'/metadata/uid','value':'owned'},{'op':'test','path':'/metadata/resourceVersion','value':'42'}])
   self.assertEqual(operations[-1]['value'][0]['conditions'],{'ready':False,'serving':True,'terminating':False})
   lab.current={'metadata':{'uid':'owned','resourceVersion':'43','labels':{m.base.RUN_LABEL:lab.run_id}}}
   lab.set_endpoint_conditions([('backend_b',False,False),('backend_a',True,True)])
   argv=lab.calls[-1][0];self.assertFalse(json.loads(argv[argv.index('-p')+1])[-1]['value'][0]['conditions']['serving'])
 def test_full_sequence_expects_recreated_B_then_serving_preservation(self):
  with tempfile.TemporaryDirectory() as tmp:
   lab=Sequence(Path(tmp));report=lab.run();self.assertEqual(report['result'],'PASS')
   self.assertIn(('stage',41000,'recreated-B','reply','B'),lab.trace)
   self.assertIn(('conditions',[('backend_b',False,True),('backend_a',True,True)]),lab.trace)
   self.assertIn(('conditions',[('backend_b',False,False),('backend_a',True,True)]),lab.trace)
   serving=[x for x in lab.trace if x[0]=='probe' and x[2].startswith('unready-serving')]
   self.assertEqual([(x[3],x[4]) for x in serving],[('reply','B'),('reply','B')])
 def test_missing_retained_state_fails_not_absence_as_success(self):
  with tempfile.TemporaryDirectory() as tmp:
   lab=APILab(Path(tmp));lab.state_snapshot=lambda *a,**kw:{'classification':'absent'}
   with patch.object(m.base,'retained_former_state',return_value=False):
    with self.assertRaisesRegex(RuntimeError,'identity lost'):lab.retained_snapshot('empty',{})

if __name__=='__main__':unittest.main()
