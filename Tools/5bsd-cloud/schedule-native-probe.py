#!/usr/bin/env python3.12
"""Schedule a native probe through the stock API with a pinned image digest."""
import argparse,json,subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--images',type=Path,required=True)
p.add_argument('--control-plane',type=Path,required=True)
a=p.parse_args();cp=a.control_plane.resolve(); images=a.images.resolve()
if not cp.is_relative_to('/usr/obj') or not images.is_relative_to('/usr/obj'): p.error('expected lab paths under /usr/obj')
digest=json.loads(images.read_text())['freebsd']['manifest']
pod={'apiVersion':'v1','kind':'Pod','metadata':{'name':'native-probe','namespace':'cloud-test','labels':{'app':'native-probe'}},
 'spec':{'nodeSelector':{'kubernetes.io/os':'freebsd'},'tolerations':[{'key':'5bsd.io/os','operator':'Equal','value':'freebsd','effect':'NoSchedule'}],
 'restartPolicy':'Never','containers':[{'name':'probe','image':'172.30.55.1:5000/5bsd/native-probe@'+digest,
 'env':[{'name':'PROBE_MESSAGE','value':'native-on-stock-kubernetes'}],
 'ports':[{'containerPort':8080}],'terminationMessagePath':'/tmp/termination-log',
 'readinessProbe':{'httpGet':{'path':'/','port':8080},'initialDelaySeconds':5,'periodSeconds':10,'timeoutSeconds':10},
 'securityContext':{'runAsUser':1000,'runAsGroup':1000,'runAsNonRoot':True}}]}}
objects={'apiVersion':'v1','kind':'List','items':[{'apiVersion':'v1','kind':'Namespace','metadata':{'name':'cloud-test'}},pod]}
(images.parent/'native-pod.json').write_text(json.dumps(objects,indent=2)+'\n')
ssh=['ssh','-o','BatchMode=yes','-o','ConnectTimeout=10','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(cp/'known_hosts'),'-i',str(cp/'id_ed25519'),'-p','22240','tester@127.0.0.1']
subprocess.run(ssh+['sudo kubectl --kubeconfig=/etc/kubernetes/admin.conf apply -f -'],input=json.dumps(objects),text=True,check=True)
