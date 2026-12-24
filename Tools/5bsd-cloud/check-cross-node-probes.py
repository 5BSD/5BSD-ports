#!/usr/bin/env python3.12
"""Qualify IPv4 HTTP pod routing and ClusterIP across Linux and 5BSD nodes."""
import argparse
import ipaddress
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
r = {'result': 'RUNNING', 'scope': 'IPv4 TCP HTTP direct pod and single-endpoint ClusterIP with explicit ready and sampled Pod/Service identity; assumes trusted API, SSH known_hosts and inherited SSH configuration; no continuous identity, UDP, IPv6, NetworkPolicy or conformance claim', 'cases': [], 'cleanup': []}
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
def valid_probe(info, name, node, namespace, baseline=None):
    meta = info.get('metadata', {})
    status = info.get('status', {})
    ready = [c for c in status.get('conditions', []) if c.get('type') == 'Ready']
    if (info.get('apiVersion') != 'v1' or info.get('kind') != 'Pod' or
            meta.get('name') != name or meta.get('namespace') != namespace or
            not meta.get('uid') or meta.get('deletionTimestamp') or
            info.get('spec', {}).get('nodeName') != node or
            len(ready) != 1 or ready[0].get('status') != 'True' or
            not status.get('podIP')):
        raise RuntimeError('invalid or unready probe pod: ' + name)
    try:
        ipaddress.IPv4Address(status['podIP'])
    except ValueError:
        raise RuntimeError('probe pod has invalid IPv4 address: ' + name)
    if baseline is not None and (meta['uid'] != baseline['metadata']['uid'] or
                                 status['podIP'] != baseline['status']['podIP']):
        raise RuntimeError('probe identity or IP changed: ' + name)
    return info

def valid_service(service, name, namespace, baseline=None):
    meta, spec = service.get('metadata', {}), service.get('spec', {})
    if (service.get('apiVersion') != 'v1' or service.get('kind') != 'Service' or
            meta.get('name') != name or meta.get('namespace') != namespace or
            not meta.get('uid') or meta.get('deletionTimestamp')):
        raise RuntimeError('invalid or terminating Service: ' + name)
    try:
        ipaddress.IPv4Address(spec.get('clusterIP', ''))
    except ValueError:
        raise RuntimeError('Service has invalid IPv4 ClusterIP: ' + name)
    if baseline is not None:
        old = baseline['spec']
        if (meta['uid'] != baseline['metadata']['uid'] or
                any(spec.get(field) != old.get(field) for field in ('clusterIP', 'selector', 'ports'))):
            raise RuntimeError('Service identity or configuration changed: ' + name)
    return service

def endpoint_matches(slices, pod, service, namespace):
    if (slices.get('apiVersion') != 'discovery.k8s.io/v1' or
            slices.get('kind') != 'EndpointSliceList' or
            slices.get('metadata', {}).get('continue')):
        return False
    items = slices.get('items', [])
    for sl in items:
        meta = sl.get('metadata', {})
        controllers = [o for o in meta.get('ownerReferences', []) if o.get('controller') is True]
        ports = sl.get('ports', [])
        if (meta.get('namespace') != namespace or meta.get('deletionTimestamp') or meta.get('labels', {}).get('kubernetes.io/service-name') != service['metadata']['name'] or
                len(controllers) != 1 or controllers[0].get('apiVersion') != 'v1' or
                controllers[0].get('kind') != 'Service' or controllers[0].get('uid') != service['metadata']['uid'] or
                sl.get('addressType') != 'IPv4' or len(ports) != 1 or
                ports[0].get('protocol') != 'TCP' or ports[0].get('port') != 8080):
            return False
    endpoints = [e for sl in items for e in sl.get('endpoints', [])]
    if len(endpoints) != 1:
        return False
    e = endpoints[0]; ref = e.get('targetRef', {}); meta = pod['metadata']
    conditions = e.get('conditions', {})
    # Require explicit ready; missing serving/terminating remain permitted by the API.
    return (conditions.get('ready') is True and conditions.get('serving') is not False and
            conditions.get('terminating') is not True and
            e.get('addresses') == [pod['status']['podIP']] and
            ref.get('kind') == 'Pod' and ref.get('namespace') == namespace and
            ref.get('name') == meta['name'] and ref.get('uid') == meta['uid'])

try:
    run(['test', '-f', '/etc/5bsd-cloud-disposable'])
    pods = {}
    for name, node in [('native-probe', '5bsd-pf-worker'), ('linux-probe', '5bsd-pf-worker'), ('linux-cp-probe', 'linux-matching-cp')]:
        info = json.loads(run(k+['get', 'pod', name, '-o', 'json']))
        pods[name] = valid_probe(info, name, node, a.namespace)
    r['pods'] = pods
    services = {}
    for mode in ('direct', 'service'):
        if mode == 'service':
            for name in pods:
                obj = {'apiVersion': 'v1', 'kind': 'Service', 'metadata': {'name': name+'-cross-qualification'}, 'spec': {'selector': {'app': name}, 'ports': [{'port': 80, 'targetPort': 8080, 'protocol': 'TCP'}]}}
                svc = json.loads(run(k+['create', '-f', '-', '-o', 'json'], json.dumps(obj)))
                created.append(svc)
                valid_service(svc, name+'-cross-qualification', a.namespace)
                ports = svc['spec'].get('ports', [])
                if (svc['spec'].get('selector') != {'app': name} or len(ports) != 1 or
                        ports[0].get('port') != 80 or ports[0].get('targetPort') != 8080 or
                        ports[0].get('protocol') != 'TCP'):
                    raise RuntimeError('created Service configuration differs')
                services[name] = svc
                save()
                deadline = time.monotonic()+60
                while True:
                    slices = json.loads(run(k+['get', 'endpointslices', '-l', 'kubernetes.io/service-name='+svc['metadata']['name'], '-o', 'json']))
                    if endpoint_matches(slices, pods[name], svc, a.namespace):
                        break
                    if time.monotonic()>deadline:
                        raise RuntimeError('EndpointSlice did not converge: '+name)
                    time.sleep(2)
        for worker in ('native-probe', 'linux-probe'):
            for source, target in ((worker, 'linux-cp-probe'), ('linux-cp-probe', worker)):
                case = {'mode': mode, 'source': source, 'target': target}
                try:
                    for probe_name in (source, target):
                        current = json.loads(run(k+['get', 'pod', probe_name, '-o', 'json']))
                        valid_probe(current, probe_name, pods[probe_name]['spec']['nodeName'], a.namespace, pods[probe_name])
                    if mode == 'service':
                        current_service = json.loads(run(k+['get', 'service', services[target]['metadata']['name'], '-o', 'json']))
                        valid_service(current_service, services[target]['metadata']['name'], a.namespace, services[target])
                    marker = 'cross-'+uuid.uuid4().hex
                    address = pods[target]['status']['podIP']+':8080' if mode=='direct' else services[target]['spec']['clusterIP']+':80'
                    response = json.loads(run(k+['exec', source, '--', '/probe', 'get', 'http://'+address+'/'+marker]))
                    if response['os'] != ('freebsd' if target=='native-probe' else 'linux') or response['uid'] != 1000:
                        raise RuntimeError('unexpected response identity: '+repr(response))
                    logs = run(k+['logs', target, '--tail=200'])
                    matches = [line for line in logs.splitlines() if 'path=/'+marker+' ' in line]
                    if len(matches) != 1:
                        raise RuntimeError('missing or duplicate target request log')
                    if mode=='direct':
                        if 'peer='+pods[source]['status']['podIP']+':' not in matches[0]:
                            raise RuntimeError('unexpected direct-path source: '+repr(matches))
                    for probe_name in (source, target):
                        current = json.loads(run(k+['get', 'pod', probe_name, '-o', 'json']))
                        valid_probe(current, probe_name, pods[probe_name]['spec']['nodeName'], a.namespace, pods[probe_name])
                    if mode == 'service':
                        current_service = json.loads(run(k+['get', 'service', services[target]['metadata']['name'], '-o', 'json']))
                        valid_service(current_service, services[target]['metadata']['name'], a.namespace, services[target])
                        current_slices = json.loads(run(k+['get', 'endpointslices', '-l', 'kubernetes.io/service-name='+services[target]['metadata']['name'], '-o', 'json']))
                        if not endpoint_matches(current_slices, pods[target], services[target], a.namespace):
                            raise RuntimeError('service endpoint identity changed')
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
            if current['metadata']['uid'] != svc['metadata']['uid']:
                raise RuntimeError('service UID changed before cleanup: '+name)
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
