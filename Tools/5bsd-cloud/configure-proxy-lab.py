#!/usr/bin/env python3.12
"""Start the staged PF kube-proxy only in the disposable two-node lab."""
import argparse,json,shlex,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane',type=Path,required=True)
p.add_argument('--worker',type=Path,required=True)
p.add_argument('--ports',type=Path,required=True)
a=p.parse_args();cp=a.control_plane.resolve();worker=a.worker.resolve()
if not all(d.is_relative_to('/usr/obj') for d in [cp,worker,a.ports.resolve()]):p.error('use lab paths under /usr/obj')
def base(target):
 d,port,user=(cp,'22240','tester') if target=='cp' else (worker,'22241','root')
 return ['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(d/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p',port,user+'@127.0.0.1']
def run(target,args,data=None):
 r=subprocess.run(base(target)+[shlex.join(args)],input=data,capture_output=True,text=True,timeout=60)
 if r.returncode:raise RuntimeError('guest operation failed: '+r.stderr[-2000:])
 return r.stdout
k=['sudo','kubectl','--kubeconfig=/etc/kubernetes/admin.conf','--request-timeout=20s']
run('worker',['test','-f','/tests/5bsd-cloud-disposable'])
run('worker',['sh','-c','if test -f /var/run/kube_proxy.pid && kill -0 "$(cat /var/run/kube_proxy.pid)" 2>/dev/null; then exit 1; fi'])
# Use the standard kube-proxy service account and RBAC. Never copy admin credentials.
token=run('cp',k+['-n','kube-system','create','token','kube-proxy','--duration=1h']).strip()
ca=run('cp',k+['config','view','--raw','-o','jsonpath={.clusters[0].cluster.certificate-authority-data}']).strip()
assert token and ca
config={'apiVersion':'v1','kind':'Config','clusters':[{'name':'lab','cluster':{'server':'https://172.30.55.1:6443','certificate-authority-data':ca}}],'users':[{'name':'proxy','user':{'token':token}}],'contexts':[{'name':'lab','context':{'cluster':'lab','user':'proxy'}}],'current-context':'lab'}
run('worker',['sh','-c','umask 077; cat > /usr/local/etc/kubernetes/kube-proxy.kubeconfig'],json.dumps(config))
proxy={'apiVersion':'kubeproxy.config.k8s.io/v1alpha1','kind':'KubeProxyConfiguration','mode':'pf','bindAddress':'172.30.55.2','healthzBindAddress':'127.0.0.1:10256','metricsBindAddress':'127.0.0.1:10249','clusterCIDR':'10.244.0.0/16','detectLocalMode':'ClusterCIDR','clientConnection':{'kubeconfig':'/usr/local/etc/kubernetes/kube-proxy.kubeconfig'}}
run('worker',['sh','-c','cat > /usr/local/etc/kubernetes/kube-proxy.yaml'],json.dumps(proxy))
binary=a.ports/'sysutils/kube-proxy/work/stage/usr/local/bin/kube-proxy'
with binary.open('rb') as src:
 r=subprocess.run(base('worker')+["cat > /tmp/kube-proxy-staged"],stdin=src,capture_output=True,timeout=60)
 if r.returncode:raise RuntimeError('binary transfer failed')
run('worker',['install','-m','0555','/tmp/kube-proxy-staged','/usr/local/bin/kube-proxy'])
# Explicitly permissive disposable-lab firewall, not a production firewall policy.
run('worker',['sh','-c','cat > /tmp/cloud-proxy-pf.conf'],'pass all\nanchor "cni-rdr/*"\n')
run('worker',['pfctl','-nf','/tmp/cloud-proxy-pf.conf'])
run('worker',['pfctl','-f','/tmp/cloud-proxy-pf.conf'])
status=run('worker',['pfctl','-si'])
if 'Status: Disabled' in status:run('worker',['pfctl','-e'])
run('worker',['sh','-c','PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/bin; export PATH; daemon -f -H -o /var/log/kube_proxy.log -p /var/run/kube_proxy.pid /usr/local/bin/kube-proxy --config=/usr/local/etc/kubernetes/kube-proxy.yaml --hostname-override=5bsd-worker --v=2'])
print('Started worker kube-proxy with standard RBAC and a one-hour lab token; no credentials logged.')
