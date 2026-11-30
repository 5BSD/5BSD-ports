#!/usr/bin/env python3.12
"""Proxy revision9 IPv4 UDP lifecycle traffic qualification; no kernel extension.
Uses the normal runner's CLI/credentials. IPv4 ClusterIP only. No PF mutation.
"""
import hashlib
import importlib.util
import json
import re
from pathlib import Path
import time

spec = importlib.util.spec_from_file_location('udp_base', Path(__file__).with_name('check-udp-service-lab.py'))
base = importlib.util.module_from_spec(spec); spec.loader.exec_module(base)
require = base.require


class PersistentTCPClient(base.Client):
    def __init__(self, lab, destination, port, source_port):
        self.connection_id=None
        super().__init__(lab,destination,port,source_port,mode='tcp-persistent-client')

    def probe(self, phase, expect='reply', tag='A', record=True):
        require(expect=='reply','persistent TCP control must receive replies')
        result=super().probe(phase,expect,tag,record=record)
        self.validate_connection(result)
        return result

    def validate_connection(self, result):
        identity=result.get('connection_id')
        require(result.get('protocol')=='tcp' and type(result.get('connections')) is int and result['connections']==1,
                'TCP control reconnected or protocol changed')
        require(isinstance(identity,str) and re.fullmatch('[0-9a-f]{32}',identity),'TCP connection identity missing')
        require(type(result.get('sequence')) is int and result['sequence']==len(self.records),'TCP sequence reset or duplicate')
        require(result.get('peer')==[self.destination,self.port],'TCP peer changed')
        if self.connection_id is None:self.connection_id=identity
        require(identity==self.connection_id,'TCP connection identity replaced')


def same_tcp_state(before,after):
    if not base.retained_former_state(before,after):return False
    old,new=before['matches'][0]['state'],after['matches'][0]['state']
    return (old.get('protocol')==new.get('protocol')==6 and
            isinstance(old.get('interface'),str) and bool(old['interface']) and
            old['interface']==new.get('interface'))


class LifecycleLab(base.Lab):
    def __init__(self, args, fixture):
        super().__init__(args, fixture)
        source=Path(__file__).read_bytes()
        (self.work/'lifecycle-runner.py').write_bytes(source)
        self.tcp_flow=None
        self.tcp_baseline=None
        self.report.update(lifecycle_runner_sha256=hashlib.sha256(source).hexdigest(),
                           qualification_scope='traffic-regression-only',fix_acceptance='NOT_QUALIFIED')

    def preflight(self):
        require(self.service_type == 'ClusterIP', 'lifecycle tier requires ClusterIP; NodePort remains separate')
        require(getattr(self.args, 'state_collector', None), 'typed collector required for lifecycle evidence')
        super().preflight()
        for role in ('client','backend_a'):
            output=self.command('cp',self.kubectl+['exec',self.fixture[role]['name'],'--',self.fixture['client']['executable'] if role=='client' else '/udp-probe','tcp-persistent-capabilities'],label='tcp-capabilities-'+role)
            capability=json.loads(output)
            require(capability=={'protocol':'tcp-persistent-v1','connections':1,'server_hard_lifetime_seconds':1800,'server_idle_seconds':30},'persistent TCP fixture capability mismatch')
        self.report['fix_acceptance'] = 'NOT_QUALIFIED'
        self.report['proxy_policy_revision'] = 9
        self.report['missing_acceptance_evidence'] = ['Separate native exact-ID deletion acknowledgement qualification']

    def start_tcp_control(self):
        client=PersistentTCPClient(self,self.control_ip,self.fixture['port'],self.fixture['source_port']+200)
        self.tcp_flow=self.start_flow(client)
        self.tcp_flow.stage('independent-TCP','reply','A')
        require(self.tcp_flow.probe('TCP-established','reply','A').get('result')=='PASS','persistent TCP establishment failed')
        self.tcp_checkpoint('established')

    def tcp_checkpoint(self,label):
        require(self.tcp_flow is not None,'persistent TCP control not running')
        require(self.tcp_flow.probe('TCP-'+label,'reply','A').get('result')=='PASS','persistent TCP control failed')
        path=self.args.state_collector
        digest=self.command('worker',['sha256','-q',path],label='tcp-collector-hash-'+label).strip()
        require(digest==self.args.state_collector_sha256,'TCP collector identity changed')
        raw=self.command('worker',[path],label='tcp-inventory-'+label)
        require(len(raw.encode())<=64*1024*1024,'oversized TCP inventory')
        def unique(pairs):
            result={}
            for key,value in pairs:
                require(key not in result,'duplicate TCP inventory key');result[key]=value
            return result
        snapshot=base.correlate_states(json.loads(raw,object_pairs_hook=unique),
            [self.pods['client']['status']['podIP'],self.fixture['source_port']+200],
            [self.control_ip,self.fixture['port']],
            [self.pods['backend_a']['status']['podIP'],self.fixture['port']],protocol=6)
        require(snapshot['classification']=='matched' and snapshot['matches'][0]['former_backend'],'TCP state absent, ambiguous or wrong backend')
        state=snapshot['matches'][0]['state']
        require(isinstance(state.get('interface'),str) and bool(state['interface']) and state['expires_in_seconds']>0,'TCP state interface/lifetime unresolved')
        snapshot.update(label=label,inventory_sha256=hashlib.sha256(raw.encode()).hexdigest(),collector_sha256=digest)
        self.report.setdefault('tcp_state_snapshots',[]).append(snapshot)
        if self.tcp_baseline is None:self.tcp_baseline=snapshot
        else:
            preserved=same_tcp_state(self.tcp_baseline,snapshot)
            snapshot['same_established_state']=preserved
            self.save()
            require(preserved,'persistent TCP PF state identity/keys replaced')
        self.save()

    def state_snapshot(self,*args,**kwargs):
        snapshot=super().state_snapshot(*args,**kwargs)
        self.tcp_checkpoint(args[0])
        return snapshot

    def provision(self):
        super().provision()
        # A separately owned control remains available while the tested Service
        # is absent. Removing a Service necessarily removes its TCP frontend too.
        p = self.fixture['port']
        obj = {'apiVersion': 'v1', 'kind': 'Service', 'metadata': {'name': self.name+'-control'},
               'spec': {'type': 'ClusterIP', 'ports': [{'name':'tcp', 'protocol':'TCP', 'port':p, 'targetPort':p}]}}
        self.control_service = self.create('service', obj)
        self.control_ip = self.control_service['created']['spec']['clusterIP']
        self.create('endpointslice', {'apiVersion':'discovery.k8s.io/v1','kind':'EndpointSlice',
            'metadata':{'name':self.name+'-control','labels':{'kubernetes.io/service-name':self.name+'-control',
                         'endpointslice.kubernetes.io/managed-by':'5bsd-udp-lab'}},
            'addressType':'IPv4','ports':[{'name':'tcp','protocol':'TCP','port':p}],
            'endpoints':[self.backend('backend_a')]})

    def controls(self, phase, port_base):
        self.check_pods()
        for record in self.objects:
            if record.get('lifecycle_deleted_uid') == record.get('uid') and record.get('uid'): continue
            current=self.get(record['resource'],record['name'])
            require(current and current['metadata']['uid']==record['uid'] and
                    current['metadata'].get('labels',{}).get(base.RUN_LABEL)==self.run_id,
                    'qualification resource ownership changed')
            if record['resource']=='service':
                keys=('type','clusterIP','ports','externalTrafficPolicy','internalTrafficPolicy')
                expected=record['created']['spec']
                require({k:current['spec'].get(k) for k in keys}=={k:expected.get(k) for k in keys},
                        'Service frontend/policy changed')
        for offset,role,tag in ((0,'backend_a','A'),(1,'backend_b','B')):
            require(self.fresh(phase+'-direct-'+tag,self.pods[role]['status']['podIP'],port_base+offset,'reply',tag).get('result')=='PASS','direct UDP control failed')
        self.tcp(phase+'-direct',self.pods['backend_a']['status']['podIP'])
        if not getattr(self,'service_absent',False):self.tcp(phase+'-service',self.destination)
        self.tcp(phase+'-independent',self.control_ip)

    def set_endpoint_conditions(self, entries):
        current=self.get('endpointslice',self.udp['name'])
        require(current and current['metadata']['uid']==self.udp['uid'] and
                current['metadata']['labels'].get(base.RUN_LABEL)==self.run_id,'EndpointSlice ownership changed')
        endpoints=[]
        for role,ready,serving in entries:
            require(type(ready) is bool and type(serving) is bool,'explicit endpoint booleans required')
            ep=self.backend(role);ep['conditions']={'ready':ready,'serving':serving,'terminating':False};endpoints.append(ep)
        patch=[{'op':'test','path':'/metadata/uid','value':self.udp['uid']},
               {'op':'test','path':'/metadata/resourceVersion','value':current['metadata']['resourceVersion']},
               {'op':'replace','path':'/endpoints','value':endpoints}]
        self.api(['patch','endpointslice',self.udp['name'],'--type=json','-p',json.dumps(patch),'-o','json'])

    def delete_owned(self, record):
        current = self.get(record['resource'],record['name'])
        require(current and current['metadata']['uid']==record['uid'], 'lifecycle delete UID changed')
        require(current['metadata'].get('labels',{}).get(base.RUN_LABEL)==self.run_id, 'lifecycle delete foreign ownership')
        group,plural = ('/api/v1','services') if record['resource']=='service' else ('/apis/discovery.k8s.io/v1','endpointslices')
        uri = group+'/namespaces/'+self.fixture['namespace']+'/'+plural+'/'+record['name']
        self.api(['delete','--raw',uri,'-f','-'], {'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':record['uid']}}, 'lifecycle-delete')
        deadline=time.monotonic()+self.args.converge_timeout
        while True:
            remaining=self.get(record['resource'],record['name'])
            if remaining is None: break
            require(remaining['metadata']['uid']==record['uid'], 'replacement appeared before deletion observed')
            require(time.monotonic()<deadline,'lifecycle delete deadline')
            time.sleep(2)
        record['lifecycle_deleted_uid']=record['uid']; self.save()

    def cleanup(self):
        # Only suppress an OLD record after successful UID-conditioned deletion
        # and observed absence. Recreated resource has its own independent record.
        all_records=self.objects
        self.objects=[r for r in all_records if r.get('lifecycle_deleted_uid')!=r.get('uid') or not r.get('uid')]
        try: super().cleanup()
        finally: self.objects=all_records; self.report['objects']=all_records

    def delete_service(self):
        self.old_service=self.service
        tested=[r for r in self.objects if r['resource']=='endpointslice' and r['name'] in (self.name+'-udp',self.name+'-tcp') and not r.get('lifecycle_deleted_uid')]
        self.delete_owned(self.service)
        self.service_absent=True
        for record in tested: self.delete_owned(record)
        deadline=time.monotonic()+self.args.converge_timeout
        while True:
            rules=self.rules('deleted-convergence')
            # Match exact address/port tokens, not a substring collision.
            import re
            match=re.search(r'\bto\s+'+re.escape(self.destination)+r'\s+port\s+(?:=\s*)?'+str(self.udp_port)+r'\b',rules)
            if not match: break
            require(time.monotonic()<deadline,'deleted Service PF rules remain')
            time.sleep(2)
        self.report.setdefault('lifecycle',[]).append({'event':'deleted','uid':self.old_service['uid'],'frontend':self.destination});self.save()

    def recreate_service(self):
        # Reuse the exact ClusterIP/ports/name with a NEW API UID. Failure to
        # reallocate this explicit IP is failure, never substitution of a new tuple.
        old=self.old_service;obj=json.loads(json.dumps(old['intent']))
        obj['spec']['clusterIP']=self.cluster_ip
        self.service=self.create('service',obj)
        require(self.service['uid']!=old['uid'],'Service recreation reused UID')
        self.configure_frontends(self.service['created'])
        require(self.cluster_ip==obj['spec']['clusterIP'],'recreation frontend changed')
        for protocol in ('udp','tcp'):
            obj={'apiVersion':'discovery.k8s.io/v1','kind':'EndpointSlice',
                 'metadata':{'name':self.name+'-'+protocol,'labels':{'kubernetes.io/service-name':self.name,'endpointslice.kubernetes.io/managed-by':'5bsd-udp-lab'}},
                 'addressType':'IPv4','ports':[{'name':protocol,'protocol':protocol.upper(),'port':self.fixture['port']}],
                 'endpoints':[self.backend('backend_b' if protocol=='udp' else 'backend_a')]}
            record=self.create('endpointslice',obj)
            if protocol=='udp':self.udp=record
        self.service_absent=False
        self.converge('backend_b')
        self.report['lifecycle'].append({'event':'recreated','old_uid':old['uid'],'new_uid':self.service['uid'],'frontend':self.destination});self.save()

    def absent_phase(self,flows,base_port):
        self.retained_phase('deleted',flows,'A','timeout',None,base_port)

    def observe_late_traffic(self, flows, port_base):
        # Two 32-second reconciliation periods plus margin. This observes
        # sustained traffic, not a deterministic old-rule in-flight insertion.
        duration=70.0
        started=time.monotonic(); rounds=0; passed=True
        self.controls('late-observation-before',port_base)
        while time.monotonic()-started < duration:
            for i,flow in enumerate(flows):
                result=flow.probe('late-observation-'+str(rounds)+'-'+str(i),'reply','A')
                passed=passed and result.get('result')=='PASS'
            rounds+=1
            remaining=duration-(time.monotonic()-started)
            if remaining>0:time.sleep(min(10.0,remaining))
        self.controls('late-observation-after',port_base+2)
        self.report['phases'].append({'phase':'same-generation-observation','result':'PASS' if passed and rounds else 'FAIL',
            'required_controls_passed':True,'observation_seconds':time.monotonic()-started,'minimum_requested_seconds':duration,
            'rounds':rounds,'deterministic_old_rule_creation':False,'state_invalidation_verified':False})
        self.save()

    def run(self):
        flows=[];self.save()
        try:
            self.preflight();self.provision();self.converge('backend_a');self.start_tcp_control()
            self.client_probe_timeout=1.0
            first=self.new_client(self.destination,self.fixture['source_port'])
            del self.client_probe_timeout
            flow=self.start_flow(first);flows.append(flow)
            flow.stage('A','reply','A')
            require(flow.probe('A-established','reply','A').get('result')=='PASS','A flow failed')
            n=self.fixture['source_port']
            self.phase('A',flow,n+1,'reply','A',n+10)
            baseline=self.state_snapshot('before-empty')
            flow.stage('transition');self.set_endpoint(None);self.converge(None)
            self.retained_snapshot('empty-converged',baseline);flow.stage('empty','reply','A')
            self.retained_phase('empty',[flow],'A','timeout',None,n+20)
            flow.stage('transition');self.set_endpoint('backend_a');self.converge('backend_a')
            flow.stage('A-restored','reply','A')
            second=self.new_client(self.destination,n+100)
            late=self.start_flow(second,tag='A');flows.append(late);late.stage('A-new','reply','A')
            require(late.probe('A-new-established','reply','A').get('result')=='PASS','new A flow failed')
            before_delete=[self.state_snapshot('before-delete-'+str(i),source_port=port) for i,port in enumerate((n,n+100))]
            for f in flows:f.stage('transition')
            self.delete_service()
            for i,port in enumerate((n,n+100)):self.retained_snapshot('deleted-converged-'+str(i),before_delete[i],source_port=port)
            for f in flows:f.stage('deleted','reply','A')
            self.absent_phase(flows,n+40)
            for f in flows:f.stage('transition')
            self.recreate_service()
            for f in flows:f.stage('recreated-B','reply','B')
            self.phase('recreated-B-old',flow,n+4,'reply','B',n+50)
            self.phase('recreated-B-new',late,n+5,'reply','B',n+60)
            for i,port in enumerate((n,n+100)):self.state_snapshot('recreated-B-'+str(i),before_delete[i],source_port=port)
            serving_baseline=[self.state_snapshot('before-serving-'+str(i),source_port=port,backend_role='backend_b') for i,port in enumerate((n,n+100))]
            for f in flows:f.stage('transition')
            self.set_endpoint_conditions([('backend_b',False,True),('backend_a',True,True)]);self.converge('backend_a')
            for f in flows:f.stage('unready-serving-B','reply','B')
            self.retained_phase('unready-serving',flows,'B','reply','A',n+80)
            for i,port in enumerate((n,n+100)):self.retained_snapshot('serving-retained-'+str(i),serving_baseline[i],source_port=port,backend_role='backend_b')
            for f in flows:f.stage('transition')
            self.set_endpoint_conditions([('backend_b',False,False),('backend_a',True,True)]);self.converge('backend_a')
            for f in flows:f.stage('nonserving-withdrawn','reply','A')
            self.phase('nonserving-old',flow,n+6,'reply','A',n+90)
            self.phase('nonserving-new',late,n+7,'reply','A',n+94)
            self.observe_late_traffic(flows,n+110)
            for i,port in enumerate((n,n+100)):self.state_snapshot('withdrawn-observation-'+str(i),serving_baseline[i],source_port=port,backend_role='backend_b')
            self.report['result']='PASS' if all(p['result']=='PASS' for p in self.report['phases']) else 'FAIL'
        except Exception as error:self.report.update(result='FAIL',error=str(error))
        finally:
            self.report['continuous_flows']=[f.finish() for f in flows]
            if self.tcp_flow is not None:
                self.report['persistent_tcp_flow']=self.tcp_flow.finish()
                if self.report['persistent_tcp_flow']['result']!='PASS':self.report['result']='FAIL'
            if any(f['result']!='PASS' for f in self.report['continuous_flows']):self.report['result']='FAIL'
            self.report['traffic_result']=self.report['result']
            if self.report.get('retained_state_result')=='FAIL':self.report['result']='FAIL'
            self.report['fix_acceptance']='TRAFFIC_PASS_NATIVE_ACK_SEPARATE' if self.report['result']=='PASS' else 'FAIL'
            self.report['state_invalidation_verified']=False
            self.cleanup()
            self.report['fix_acceptance']='TRAFFIC_PASS_NATIVE_ACK_SEPARATE' if self.report['result']=='PASS' else 'FAIL'
            self.save()
        return self.report


if __name__=='__main__':raise SystemExit(base.main(lab_class=LifecycleLab))
