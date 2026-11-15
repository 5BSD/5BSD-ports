#!/usr/bin/env python3.12
"""Qualify IPv4 HTTP pod routing and ClusterIP across Linux and 5BSD nodes."""
import argparse
import json
import shlex
import subprocess
import time
import traceback
import uuid
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane', type=Path, required=True)
p.add_argument('--work', type=Path, required=True)
p.add_argument('--cp-port', type=int, default=22245)
p.add_argument('--namespace', default='pf-worker-test')
a = p.parse_args()
cp, w = a.control_plane.resolve(), a.work.resolve()
if w.exists() or not all(x.is_relative_to('/usr/obj') for x in (cp, w)):
    p.error('new work directory and control-plane directory under /usr/obj required')
w.mkdir()
(w / 'runner.py').write_bytes(Path(__file__).read_bytes())
ssh = ['ssh', '-o', 'ControlMaster=auto', '-o', 'ControlPersist=60', '-o', 'ControlPath='+str(w/'cp.sock'), '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile='+str(cp/'known_hosts'), '-i', str(cp/'id_ed25519'), '-p', str(a.cp_port), 'tester@127.0.0.1']
k = ['sudo', 'kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=20s', '-n', a.namespace]
r = {'result': 'RUNNING', 'scope': 'IPv4 TCP HTTP direct pod and single-endpoint ClusterIP across two nodes; no UDP, IPv6, NetworkPolicy or conformance claim', 'cases': [], 'cleanup': []}
created = []
def save():
    (w/'result.json').write_text(json.dumps(r, indent=2)+'\n')
def run(args, data=None):
    z = subprocess.run(ssh+[shlex.join(args)], input=data, capture_output=True, text=True, timeout=180)
    with (w/'commands.jsonl').open('a') as f:
        f.write(json.dumps({'args': args, 'input': data, 'exit': z.returncode, 'stdout': z.stdout, 'stderr': z.stderr})+'\n')
    if z.returncode:
        raise RuntimeError(z.stderr[-2000:])
    return z.stdout
try:
    run(['test', '-f', '/etc/5bsd-cloud-disposable'])
    pods = {}
    for name, node in [('native-probe', '5bsd-pf-worker'), ('linux-probe', '5bsd-pf-worker'), ('linux-cp-probe', 'linux-matching-cp')]:
        info = json.loads(run(k+['get', 'pod', name, '-o', 'json']))
        assert info['spec']['nodeName'] == node
        assert any(c['type']=='Ready' and c['status']=='True' for c in info['status']['conditions'])
        pods[name] = info
    r['pods'] = pods
    services = {}
    for mode in ('direct', 'service'):
        if mode == 'service':
            for name in pods:
                obj = {'apiVersion': 'v1', 'kind': 'Service', 'metadata': {'name': name+'-cross-qualification'}, 'spec': {'selector': {'app': name}, 'ports': [{'port': 80, 'targetPort': 8080, 'protocol': 'TCP'}]}}
                svc = json.loads(run(k+['create', '-f', '-', '-o', 'json'], json.dumps(obj)))
                created.append(svc)
                services[name] = svc
                save()
                deadline = time.monotonic()+60
                while True:
                    slices = json.loads(run(k+['get', 'endpointslices', '-l', 'kubernetes.io/service-name='+svc['metadata']['name'], '-o', 'json']))
                    eps = [e for s in slices['items'] for e in s['endpoints']]
                    if len(eps)==1 and eps[0].get('conditions', {}).get('ready') and eps[0]['addresses']==[pods[name]['status']['podIP']]:
                        break
                    if time.monotonic()>deadline:
                        raise RuntimeError('EndpointSlice did not converge: '+name)
                    time.sleep(2)
        for worker in ('native-probe', 'linux-probe'):
            for source, target in ((worker, 'linux-cp-probe'), ('linux-cp-probe', worker)):
                case = {'mode': mode, 'source': source, 'target': target}
                try:
                    marker = 'cross-'+uuid.uuid4().hex
                    address = pods[target]['status']['podIP']+':8080' if mode=='direct' else services[target]['spec']['clusterIP']+':80'
                    response = json.loads(run(k+['exec', source, '--', '/probe', 'get', 'http://'+address+'/'+marker]))
                    assert response['os']==('freebsd' if target=='native-probe' else 'linux') and response['uid']==1000, response
                    logs = run(k+['logs', target, '--tail=200'])
                    matches = [line for line in logs.splitlines() if 'path=/'+marker+' ' in line]
                    assert len(matches)==1, 'missing or duplicate target request log'
                    if mode=='direct':
                        assert 'peer='+pods[source]['status']['podIP']+':' in matches[0], matches
                    case.update(result='PASS', response=response, request_log=matches[0])
                except Exception as e:
                    case.update(result='FAIL', error=repr(e))
                r['cases'].append(case)
                save()
    r['result'] = 'PASS' if len(r['cases'])==8 and all(c['result']=='PASS' for c in r['cases']) else 'FAIL'
except Exception as e:
    r.update(result='FAIL', error=repr(e), traceback=traceback.format_exc())
finally:
    for svc in reversed(created):
        name = svc['metadata']['name']
        try:
            current = json.loads(run(k+['get', 'service', name, '-o', 'json']))
            assert current['metadata']['uid']==svc['metadata']['uid']
            options = {'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': svc['metadata']['uid']}}
            run(k+['delete', '--raw=/api/v1/namespaces/'+a.namespace+'/services/'+name, '-f', '-'], json.dumps(options))
            if run(k+['get', 'service', name, '--ignore-not-found', '-o', 'json']).strip():
                raise RuntimeError('service remains after UID-guarded deletion')
            r['cleanup'].append({'name': name, 'result': 'DELETED'})
        except Exception as e:
            r['result'] = 'FAIL'
            r['cleanup'].append({'name': name, 'error': repr(e)})
    save()
    subprocess.run(ssh[:-1]+['-O', 'exit', ssh[-1]], capture_output=True, timeout=15)
print(json.dumps({key: value for key, value in r.items() if key!='pods'}, indent=2))
raise SystemExit(r['result']!='PASS')
