#!/usr/bin/env python3.12
"""Disk emptyDir/ConfigMap restart qualification; no PV/CSI or nonroot claim."""
import argparse, hashlib, json, shlex, subprocess, time, uuid
from pathlib import Path
from storage_recovery_evidence import identity, is_ready, check_restart, resume_prior, load_resume, EvidenceError

def require(value, message):
    if not value: raise EvidenceError(message)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ['control-plane','worker','probe-images','output','ssh-key']:
        p.add_argument('--'+arg,type=Path,required=True)
    for role in ['control-plane','worker']:
        p.add_argument('--'+role+'-port',type=int,required=True)
    p.add_argument('--node-name',required=True)
    p.add_argument('--cluster-uid',required=True,help='Expected kube-system namespace UID')
    p.add_argument('--resume-from',type=Path)
    p.add_argument('--resume-sha256',help='Independently retained hash of prior evidence')
    a=p.parse_args()
    cp,w,images,out,key=[x.resolve() for x in [a.control_plane,a.worker,a.probe_images,a.output,a.ssh_key]]
    if not all(x.is_relative_to('/usr/obj') for x in [cp,w,images,out,key]) or out.exists():p.error('use lab paths and a new output')
    if not all(1<=x<=65535 for x in [a.control_plane_port,a.worker_port]) or a.control_plane_port==a.worker_port:p.error('distinct explicit SSH ports required')
    if bool(a.resume_from)!=bool(a.resume_sha256):p.error('resume requires prior evidence and externally retained SHA256')
    previous={}
    if a.resume_from:
        if not a.resume_from.resolve().is_relative_to('/usr/obj'):p.error('resume evidence must be a lab path')
        previous=load_resume(a.resume_from,a.resume_sha256)
    ownership=dict(control_plane=str(cp),worker=str(w),control_plane_port=a.control_plane_port,worker_port=a.worker_port,node=a.node_name,cluster_uid=a.cluster_uid,key_sha256=hashlib.sha256(key.read_bytes()).hexdigest(),cp_hosts_sha256=hashlib.sha256((cp/'known_hosts').read_bytes()).hexdigest(),worker_hosts_sha256=hashlib.sha256((w/'known_hosts').read_bytes()).hexdigest())
    if previous:require(previous.get('ownership')==ownership,'resume ownership changed')
    record=dict(evidence_format=2,scope='disk emptyDir and ConfigMap on one worker; no PV, CSI, nonroot, quota or reboot acceptance',ownership=ownership,cases=[],result='RUNNING')
    def save():
        # Stop intent reaches stable storage before sending the disruptive command.
        import os
        temporary=out.with_name(out.name+'.tmp')
        with temporary.open('w') as f:
            json.dump(record,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
        os.replace(temporary,out)
        directory=os.open(out.parent,os.O_RDONLY)
        try:os.fsync(directory)
        finally:os.close(directory)
    def run(target,args,data=None,check=True,timeout=60):
        d,port,user=(cp,a.control_plane_port,'tester') if target=='cp' else (w,a.worker_port,'root')
        r=subprocess.run(['ssh','-F','/dev/null','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(key),'-p',str(port),user+'@127.0.0.1',shlex.join(args)],input=data,text=True,capture_output=True,timeout=timeout)
        if check and r.returncode:raise RuntimeError(r.stderr[-2500:])
        return r
    k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=25s']
    ns=k+['-n','cloud-test']
    def pod(name,timeout=60):return json.loads(run('cp',ns+['get','pod',name,'-o','json'],timeout=timeout).stdout)
    def ready(name,old=None):
        end=time.monotonic()+180
        while True:
            remaining=end-time.monotonic()
            if remaining<=0:raise TimeoutError(name+' readiness/restart deadline')
            item=pod(name,timeout=min(60,remaining))
            if time.monotonic()>=end:raise TimeoutError(name+' readiness/restart deadline')
            if old is not None:
                if check_restart(item,old):return item
            elif is_ready(item):identity(item);return item
            remaining=end-time.monotonic()
            if remaining<=0:raise TimeoutError(name+' readiness/restart deadline')
            time.sleep(min(3,remaining))
    def success(name,**data):record['cases'].append(dict(name=name,result='PASS',**data));save()
    def read_value(name,path):
        text=run('cp',ns+['exec',name,'--','/probe','read',path]).stdout
        require(text.endswith('\n'),'probe read missing framing newline')
        return text[:-1]
    try:
        run('worker',['test','-f','/tests/5bsd-cloud-disposable'])
        require(run('cp',k+['get','namespace','kube-system','-o','jsonpath={.metadata.uid}']).stdout==a.cluster_uid,'wrong control-plane cluster')
        items=[dict(apiVersion='v1',kind='ConfigMap',metadata=dict(name='storage-probe',namespace='cloud-test'),data=dict(value='config-fixture'))]
        for kind in ['native','linux']:
            raw=json.loads((images/(kind+'-pod.json')).read_text())
            item=next(x for x in raw['items'] if x['kind']=='Pod') if raw['kind']=='List' else raw
            require(len(item['spec']['containers'])==1,'single-container fixture required')
            item['metadata']=dict(name=kind+'-storage',namespace='cloud-test',labels=dict(app=kind+'-storage'))
            spec=item['spec'];spec['restartPolicy']='Always';spec['nodeName']=a.node_name
            spec['volumes']=[dict(name='data',emptyDir={}),dict(name='configuration',configMap=dict(name='storage-probe',defaultMode=438))]
            spec['containers'][0]['volumeMounts']=[dict(name='data',mountPath='/data'),dict(name='configuration',mountPath='/config',readOnly=True)]
            items.append(item)
        manifest=dict(apiVersion='v1',kind='List',items=items);record['manifest']=manifest;save()
        if previous:require(previous.get('manifest')==manifest,'resume fixture changed')
        else:run('cp',ns+['create','-f','-'],json.dumps(manifest))
        for kind in ['native','linux']:
            name=kind+'-storage';initial=ready(name);old=identity(initial)
            require(old['node']==a.node_name,'pod landed on wrong worker')
            prior_cases=[x for x in previous.get('cases',[]) if x.get('name','').startswith(name+'-')]
            resumed=bool(prior_cases)
            if resumed:
                old,_=resume_prior(previous,name,initial);value=old['value']
            else:value='retained-'+uuid.uuid4().hex+'-'+kind
            success(name+'-ready',**{x:old[x] for x in ['podUID','node','containerName','containerID','restartCount']})
            require(read_value(name,'/config/value')=='config-fixture','ConfigMap read mismatch')
            denial=run('cp',ns+['exec',name,'--','/probe','write','/config/value','must-not-change'],check=False)
            require(denial.returncode!=0 and 'read-only file system' in denial.stderr.lower(),'expected EROFS')
            require(read_value(name,'/config/value')=='config-fixture','ConfigMap modified')
            success(name+'-readonly-config',stderr=denial.stderr)
            if not resumed:run('cp',ns+['exec',name,'--','/probe','write','/data/value',value])
            require(read_value(name,'/data/value')==value,'emptyDir exact value mismatch')
            success(name+'-emptydir-write-read')
            intent={x:old[x] for x in ['podUID','node','containerName','containerID','restartCount']}
            record['cases'].append(dict(name=name+'-stop-intent',result='INTENT',value=value,**intent));save()
            if not resumed:
                # Confirm the targeted runtime actually owns this precise Pod/container.
                cid=old['containerID'].removeprefix('cri-o://')
                cri=['crictl','--runtime-endpoint','unix:///var/run/crio/crio.sock']
                status=json.loads(run('worker',cri+['inspect',cid]).stdout)['status']
                require(status.get('id')==cid and status.get('labels',{}).get('io.kubernetes.pod.uid')==old['podUID'] and status.get('metadata',{}).get('name')==old['containerName'],'worker runtime identity mismatch')
                require(identity(pod(name))==intent,'pod changed before stop')
                run('worker',cri+['stop','--timeout','10',cid])
            recovered=ready(name,old)
            require(read_value(name,'/data/value')==value,'retained value mismatch')
            require(identity(pod(name))==identity(recovered),'pod changed during readback')
            success(name+'-restart-retains-emptydir',value=value,**identity(recovered))
        record['result']='PASS'
    except (subprocess.TimeoutExpired,TimeoutError) as error:record.update(result='INCONCLUSIVE',error=str(error))
    except Exception as error:record.update(result='FAIL',error=str(error))
    if a.resume_from:record.update(resume_source=str(a.resume_from.resolve()),resume_sha256=a.resume_sha256)
    save();print(json.dumps({k:v for k,v in record.items() if k!='manifest'},indent=2));return record['result']!='PASS'
if __name__=='__main__':raise SystemExit(main())
