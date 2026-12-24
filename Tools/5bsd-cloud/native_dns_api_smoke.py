#!/usr/local/bin/python3.12
"""Experimental disposable-node native CoreDNS API smoke; requires review before live use."""
import argparse, importlib.util, ipaddress, json, os, re, subprocess, time, urllib.error, urllib.request, urllib.parse, uuid
from pathlib import Path
import native_dns_owned as own
import native_dns_query as dns
import native_dns_runtime as runtime

BASE=Path(__file__).resolve().with_name('linux-bound-pod-smoke.py')
spec=importlib.util.spec_from_file_location('base', BASE);base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
INVENTORY=Path(__file__).resolve().with_name('cross-node-guest-inventory-candidate.py')
spec=importlib.util.spec_from_file_location('inventory', INVENTORY);inventory=importlib.util.module_from_spec(spec);spec.loader.exec_module(inventory)


def require(ok, message):
    if not ok:raise RuntimeError(message)


def create_owned(req, path, obj, token, timeout, clock=time.monotonic, sleep=time.sleep):
    meta=obj['metadata']; name=meta['name']; namespace=meta['namespace']
    try:
        result=req('POST',path,obj)
        return own.owned_uid(result,name,namespace,token),None
    except Exception as err:
        # A transport error or server timeout may follow acceptance. Never infer
        # absence from one 404; preserve unresolved outcome after deadline.
        deadline=clock()+timeout; last=None
        while True:
            try:
                result=req('GET',path+'/'+name,None)
                return own.owned_uid(result,name,namespace,token),str(err)
            except urllib.error.HTTPError as e:
                last=str(e)
                if e.code != 404:break
            except (TimeoutError,OSError) as e:last=str(e)
            except ValueError as e:
                raise RuntimeError('indeterminate create '+path+'/'+name+' token='+token+' ownership mismatch: '+str(e)) from e
            if clock()>=deadline:break
            sleep(1)
        raise RuntimeError('indeterminate create '+path+'/'+name+' token='+token+' last='+str(last)) from err


def delete_owned(req, path, name, namespace, token, uid, timeout, clock=time.monotonic, sleep=time.sleep):
    deadline=clock()+timeout;last=None
    while True:
        try:
            current=req('GET',path+'/'+name,None)
        except urllib.error.HTTPError as e:
            if e.code==404:return
            last=str(e)
        except (TimeoutError,OSError) as e:last=str(e)
        else:
            require(own.owned_uid(current,name,namespace,token)==uid,'UID changed during cleanup')
            try:req('DELETE',path+'/'+name,own.delete_options(uid))
            except (urllib.error.HTTPError,TimeoutError,OSError) as e:last=str(e)
        if clock()>=deadline:raise RuntimeError('owned API cleanup timed out: '+str(last))
        sleep(3)


def query_both(address, port, name, expected, timeout, ask=dns.ask, clock=time.monotonic, sleep=time.sleep):
    deadline=clock()+timeout;last=None
    while True:
        try:
            return {proto:ask(address,port,name,expected,proto) for proto in ('udp','tcp')}
        except (OSError, ValueError) as e:
            last=e
            if clock()>=deadline:raise RuntimeError('DNS queries did not converge: '+str(last)) from e
            sleep(2)


def verify_endpoints(slices, service_uid, pod_uid, pod_ip):
    ready=[]
    for item in slices:
        endpoints=item.get('endpoints') or []
        if endpoints and not any(o.get('kind')=='Service' and o.get('uid')==service_uid for o in (item.get('metadata',{}).get('ownerReferences') or [])):
            raise RuntimeError('unexpected EndpointSlice owner')
        for endpoint in endpoints:
            if (endpoint.get('targetRef') or {}).get('uid')!=pod_uid or endpoint.get('addresses')!=[pod_ip]:
                raise RuntimeError('unexpected DNS Service endpoint')
            if (endpoint.get('conditions') or {}).get('ready') is True:ready.append(pod_ip)
    return ready == [pod_ip]


def owned_slices_remaining(slices, service_uid):
    return [x for x in slices if any(o.get('kind')=='Service' and o.get('uid')==service_uid for o in (x.get('metadata',{}).get('ownerReferences') or []))]


def verify_service(service, expected, namespace, token, uid, expected_ip=None):
    name=expected['metadata']['name']
    require(own.owned_uid(service,name,namespace,token)==uid,'Service UID changed')
    spec=service.get('spec') or {};expected_spec=expected['spec']
    require(spec.get('selector')==expected_spec['selector'],'Service selector changed')
    actual={(x.get('name'),x.get('protocol'),x.get('port'),x.get('targetPort')) for x in (spec.get('ports') or [])}
    wanted={(x.get('name'),x.get('protocol'),x.get('port'),x.get('targetPort')) for x in expected_spec['ports']}
    require(len(spec.get('ports') or [])==len(wanted) and actual==wanted,'Service ports changed')
    address=str(ipaddress.IPv4Address(spec.get('clusterIP')))
    if expected_ip is not None:require(address==expected_ip,'Service ClusterIP changed')
    return address


def verify_pod_spec(pod, node, service_account, image, config_name):
    spec=pod.get('spec') or {};containers=spec.get('containers') or []
    require(spec.get('nodeName')==node and spec.get('serviceAccountName')==service_account,'Pod placement or service account changed')
    require(spec.get('automountServiceAccountToken') is True,'service account token automount disabled')
    require(spec.get('hostNetwork',False) is False and spec.get('hostPID',False) is False and spec.get('hostIPC',False) is False,'unexpected host namespaces')
    require(not spec.get('runtimeClassName') and not spec.get('initContainers') and len(containers)==1,'unexpected runtime class, init container, or sidecar')
    container=containers[0]
    require(container.get('name')=='coredns' and container.get('image')==image and container.get('imagePullPolicy')=='Never','Pod image changed')
    require(container.get('args')==['-conf','/etc/coredns/Corefile'],'Pod command changed')
    require(not container.get('command'),'Pod entrypoint changed')
    mounts=[x for x in (container.get('volumeMounts') or []) if x.get('name')=='config']
    require(len(mounts)==1 and mounts[0].get('mountPath')=='/etc/coredns' and mounts[0].get('readOnly') is True,'Corefile mount changed')
    volumes=[x for x in (spec.get('volumes') or []) if x.get('name')=='config']
    require(len(volumes)==1 and (volumes[0].get('configMap') or {}).get('name')==config_name,'Corefile source changed')


def verify_config(config, expected, namespace, token, uid):
    require(own.owned_uid(config,expected['metadata']['name'],namespace,token)==uid,'ConfigMap UID changed')
    require(config.get('immutable') is True and config.get('data')==expected['data'] and not config.get('binaryData'),'Corefile data changed')


def required_rbac_checks():
    # CoreDNS v1.15.0 controller creates global informers; pods disabled
    # does not start the pod informer. EndpointSlice is enabled by default.
    return [(verb, resource) for resource in ('services','namespaces','endpointslices.discovery.k8s.io') for verb in ('list','watch')]


def cri_command(executable, endpoint):
    # Bind both APIs explicitly; a host crictl.yaml or environment may otherwise
    # redirect image inspection away from the runtime being tested.
    return [executable,'--runtime-endpoint',endpoint,'--image-endpoint',endpoint,'--timeout','120s']


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for v in ('node','pod-cidr','crictl','runtime-endpoint','lease-dir','image','namespace','service-account','kubeconfig','binary-sha256','manifest-sha256'):
        p.add_argument('--'+v,required=True)
    p.add_argument('--timeout',type=int,default=240);p.add_argument('--cleanup-timeout',type=int,default=180);a=p.parse_args()
    marker=Path('/etc/5bsd-cloud-disposable')
    require(os.geteuid()==0 and marker.is_file() and not marker.is_symlink(),'root and non-symlink disposable marker required')
    require(1<=a.timeout<=3600 and 1<=a.cleanup_timeout<=3600,'invalid timeout')
    require(re.fullmatch(r'[a-f0-9]{64}',a.manifest_sha256) is not None and a.image.endswith('@sha256:'+a.manifest_sha256),'explicit matching image manifest SHA-256 required')
    require(re.fullmatch(r'[a-f0-9]{64}',a.binary_sha256) is not None,'explicit binary SHA-256 required')
    cidr=ipaddress.IPv4Network(a.pod_cidr,strict=True);require(cidr.is_private,'private PodCIDR required')
    require(Path(a.crictl).is_absolute() and Path(a.crictl).is_file() and os.access(a.crictl,os.X_OK),'invalid crictl')
    require(a.runtime_endpoint.startswith('unix:///') and '..' not in Path(a.runtime_endpoint[7:]).parts,'invalid CRI endpoint')
    lease=Path(a.lease_dir);require(lease.is_absolute() and lease.is_dir() and not lease.is_symlink(),'invalid lease directory')
    require(Path(a.kubeconfig).is_absolute() and Path(a.kubeconfig).is_file(),'absolute kubeconfig required')
    def run(cmd):return subprocess.check_output(cmd,stderr=subprocess.PIPE,text=True,timeout=150).strip()
    require(run(['hostname'])==a.node,'run on target worker for local CRI and lease inventory')
    k=['kubectl','--kubeconfig='+a.kubeconfig,'--request-timeout=90s'];cri=cri_command(a.crictl,a.runtime_endpoint)
    node=json.loads(run(k+['get','node',a.node,'-o','json']))
    require(node.get('spec',{}).get('unschedulable') is True and node['spec'].get('podCIDR')==str(cidr),'cordon and PodCIDR mismatch')
    require(node.get('status',{}).get('nodeInfo',{}).get('operatingSystem')=='freebsd','node OS not FreeBSD')
    images=json.loads(run(cri+['images','-o','json']))['images'];require(any(a.image in (x.get('repoDigests') or []) for x in images),'exact image digest not cached')
    image_evidence=inventory.image_evidence(json.loads(run(cri+['inspecti','-o','json',a.image])),a.image,'freebsd')
    runtime_evidence=inventory.default_runtime_evidence(json.loads(run(cri+['info','-o','json'])),'FreeBSD')
    inventory.lease_present(lease,'0.0.0.0')
    run(k+['-n',a.namespace,'get','serviceaccount',a.service_account,'-o','name'])
    identity='system:serviceaccount:'+a.namespace+':'+a.service_account
    for verb,resource in required_rbac_checks():
        require(run(k+['auth','can-i',verb,resource,'--all-namespaces','--as='+identity])=='yes','service account RBAC unavailable for '+verb+' '+resource)
    token=uuid.uuid4().hex[:24];objects=own.make_objects(a.namespace,token,a.node,a.image,a.service_account)
    pod_ip=None
    dns_service_name=objects[3]['metadata']['name']
    endpoint_path='/apis/discovery.k8s.io/v1/namespaces/'+a.namespace+'/endpointslices?labelSelector='+urllib.parse.quote('kubernetes.io/service-name='+dns_service_name)
    name=objects[0]['metadata']['name'];prefix='/api/v1/namespaces/'+a.namespace+'/'
    paths=[prefix+'configmaps',prefix+'pods',prefix+'services',prefix+'services'];records=[];report={'result':'FAIL','owned':[],'cleanup':{},'token':token,'image_evidence':image_evidence,'configured_default_runtime':runtime_evidence,'runtime_evidence_scope':'configured default only; sandbox execution not independently proven'}
    proxy=subprocess.Popen(k+['proxy','--address=127.0.0.1','--port=0'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    try:
        url=base.proxy_address(proxy)
        def req(method,path,data=None):
            request=urllib.request.Request(url+path,data=None if data is None else json.dumps(data).encode(),method=method,headers={'Content-Type':'application/json'})
            with urllib.request.urlopen(request,timeout=90) as response:return json.load(response)
        # Record each object immediately; cleanup covers every accepted create.
        for path,obj in zip(paths,objects):
            uid,recovered=create_owned(req,path,obj,token,a.cleanup_timeout)
            object_name=obj['metadata']['name']
            records.append((path,uid,object_name));report['owned'].append({'path':path+'/'+object_name,'uid':uid,'create_error':recovered})
        verify_config(req('GET',paths[0]+'/'+name,None),objects[0],a.namespace,token,records[0][1])
        deadline=time.monotonic()+a.timeout;pod_ip=None
        while True:
            pod=req('GET',paths[1]+'/'+name,None);require(own.owned_uid(pod,name,a.namespace,token)==records[1][1],'pod UID changed')
            verify_pod_spec(pod,a.node,a.service_account,a.image,name)
            status=pod.get('status') or {}; containers=status.get('containerStatuses') or []
            if status.get('podIP'):
                candidate_ip=status['podIP'];require(ipaddress.IPv4Address(candidate_ip) in cidr,'Pod IP outside node PodCIDR');pod_ip=candidate_ip
            if status.get('phase')=='Running' and status.get('podIP') and containers and all(c.get('ready') for c in containers):
                pod_ip=status['podIP'];break
            if time.monotonic()>=deadline:raise RuntimeError('native CoreDNS readiness timeout')
            time.sleep(3)
        require(ipaddress.IPv4Address(pod_ip) in cidr,'Pod IP outside node PodCIDR')
        inventory.verify_default_unchanged(inventory.default_runtime_evidence(json.loads(run(cri+['info','-o','json'])),'FreeBSD'),runtime_evidence)
        runtime_before=runtime.inspect_runtime(run,cri,inventory,records[1][1],pod_ip,image_evidence['image_id'],a.binary_sha256)
        svc=req('GET',paths[2]+'/'+name,None)
        service_ip=verify_service(svc,objects[2],a.namespace,token,records[2][1])
        qname=name+'.'+a.namespace+'.svc.cluster.local'
        results=query_both(pod_ip,1053,qname,service_ip,a.timeout)
        dns_service=req('GET',paths[3]+'/'+dns_service_name,None)
        dns_ip=verify_service(dns_service,objects[3],a.namespace,token,records[3][1])
        deadline=time.monotonic()+a.timeout
        while not verify_endpoints(req('GET',endpoint_path,None)['items'],records[3][1],records[1][1],pod_ip):
            if time.monotonic()>=deadline:raise RuntimeError('DNS Service endpoint timeout')
            time.sleep(3)
        service_results=query_both(dns_ip,1053,qname,service_ip,a.timeout)
        require(verify_endpoints(req('GET',endpoint_path,None)['items'],records[3][1],records[1][1],pod_ip),'DNS Service endpoint changed during queries')
        verify_service(req('GET',paths[2]+'/'+name,None),objects[2],a.namespace,token,records[2][1],service_ip)
        verify_service(req('GET',paths[3]+'/'+dns_service_name,None),objects[3],a.namespace,token,records[3][1],dns_ip)
        pod=req('GET',paths[1]+'/'+name,None);require(own.owned_uid(pod,name,a.namespace,token)==records[1][1],'pod UID changed after queries')
        verify_pod_spec(pod,a.node,a.service_account,a.image,name)
        verify_config(req('GET',paths[0]+'/'+name,None),objects[0],a.namespace,token,records[0][1])
        inventory.verify_default_unchanged(inventory.default_runtime_evidence(json.loads(run(cri+['info','-o','json'])),'FreeBSD'),runtime_evidence)
        runtime_after=runtime.inspect_runtime(run,cri,inventory,records[1][1],pod_ip,image_evidence['image_id'],a.binary_sha256)
        require(runtime_after==runtime_before,'runtime identity changed during DNS queries')
        report['runtime_observation']=runtime_after
        report.update(result='PASS',pod_ip=pod_ip,service_ip=service_ip,dns_service_ip=dns_ip,query=qname,pod_answers=results,service_answers=service_results)
    except Exception as e:
        report['error']=str(e)
        if 'indeterminate create' in str(e):
            report['manual_recovery']='Read the named resource and verify namespace, run-token label and UID; delete only with that UID precondition. A 404 alone is not proof that a timed-out create will never appear.'
    finally:
        for path,uid,object_name in reversed(records):
            try:
                delete_owned(req,path,object_name,a.namespace,token,uid,a.cleanup_timeout)
                report['cleanup'][path+'/'+object_name]='API_DELETED'
                if object_name==objects[3]['metadata']['name'] and endpoint_path:
                    deadline=time.monotonic()+a.cleanup_timeout
                    while True:
                        slices=req('GET',endpoint_path,None)['items']
                        old=owned_slices_remaining(slices,uid)
                        if not old:break
                        if time.monotonic()>=deadline:raise RuntimeError('owned EndpointSlice cleanup timed out')
                        time.sleep(3)
                    report['cleanup'][path+'/'+object_name]='API_AND_ENDPOINTS_DELETED'
                if path==paths[1]:
                    def validated_items():
                        data=json.loads(run(cri+['pods','-o','json']))
                        inventory.sandbox_ids(data,uid) # Reject incomplete or malformed inventory.
                        return data['items']
                    result={};base.wait_sandbox_cleanup(validated_items,lambda:inventory.lease_present(lease,pod_ip) if pod_ip else False,uid,result,timeout=a.cleanup_timeout)
                    report['cleanup'][path+'/'+object_name]=result
                    if not pod_ip:
                        result.pop('immediate_lease_exists',None);result.pop('lease_exists',None)
                        result['lease_check']='UNKNOWN_NO_POD_IP'
                        raise RuntimeError('Pod IP unavailable; lease cleanup cannot be verified')
            except Exception as e:
                key=path+'/'+object_name; previous=report['cleanup'].get(key)
                report['cleanup'][key]={'error':str(e),'previous':previous};report['result']='FAIL'
        proxy.terminate()
        try:proxy.wait(timeout=10)
        except subprocess.TimeoutExpired:proxy.kill();proxy.wait()
        proxy.stdout.close()
        print(json.dumps(report,indent=2),flush=True)
    if report['result']!='PASS':raise SystemExit(1)

if __name__=='__main__':main()
