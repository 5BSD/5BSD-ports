#!/usr/bin/env python3
"""Direct-bind one disposable Linux Pod; verify its CRI and CNI cleanup.

Run as root on a disposable control-plane guest with a cordoned target node.
Does not test traffic, DNS, scheduling, or network policy.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import select
import subprocess
import time
import urllib.error
import urllib.request
import uuid


def wait_sandbox_cleanup(get_items, lease_exists, uid, report, timeout=180, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + timeout
    first = True
    while True:
        remaining = [x['id'] for x in get_items() if x.get('metadata', {}).get('uid') == uid]
        lease = lease_exists()
        if first:
            report['immediate_remaining_sandboxes'] = remaining
            report['immediate_lease_exists'] = lease
            first = False
        report['remaining_sandboxes'] = remaining
        report['lease_exists'] = lease
        if not remaining and not lease:
            return
        if clock() >= deadline:
            raise RuntimeError('sandbox or lease cleanup timed out')
        sleep(5)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    for option in ('node', 'pod-cidr', 'crictl', 'runtime-endpoint', 'image', 'lease-dir'):
        p.add_argument('--' + option, required=True)
    p.add_argument('--timeout', type=int, default=240)
    p.add_argument('--cleanup-timeout', type=int, default=180)
    p.add_argument('--cri-timeout', type=int, default=120)
    a = p.parse_args(argv)
    if not re.fullmatch(r'[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?', a.node): p.error('invalid node')
    try: a.pod_cidr = ipaddress.IPv4Network(a.pod_cidr, strict=True)
    except ValueError as e: p.error(str(e))
    if not a.pod_cidr.is_private: p.error('private PodCIDR required')
    if not re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}', a.image): p.error('digest-qualified image required')
    if not Path(a.crictl).is_absolute() or not Path(a.lease_dir).is_absolute(): p.error('absolute crictl and lease-dir paths required')
    if not a.runtime_endpoint.startswith('unix:///') or '..' in Path(a.runtime_endpoint[7:]).parts: p.error('local absolute unix runtime endpoint required')
    if any(not 1 <= n <= 3600 for n in (a.timeout, a.cleanup_timeout, a.cri_timeout)): p.error('timeouts must be 1..3600 seconds')
    return a


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.PIPE).strip()


def proxy_address(proxy, timeout=30, clock=time.monotonic):
    deadline = clock() + timeout
    data = b''
    while b'\n' not in data:
        remaining = deadline - clock()
        if remaining <= 0:
            raise RuntimeError('kubectl proxy startup timed out')
        ready, _, _ = select.select([proxy.stdout], [], [], remaining)
        if not ready:
            raise RuntimeError('kubectl proxy startup timed out')
        chunk = os.read(proxy.stdout.fileno(), 1024)
        if not chunk:
            raise RuntimeError('kubectl proxy exited before readiness (status ' + str(proxy.poll()) + ')')
        data += chunk
        if len(data) > 4096:
            raise RuntimeError('kubectl proxy emitted excessive startup output')
    line = data.split(b'\n', 1)[0].decode('utf-8', errors='replace').strip()
    match = re.fullmatch(r'Starting to serve on 127\.0\.0\.1:(\d+)', line)
    if not match or not 1 <= int(match.group(1)) <= 65535:
        raise RuntimeError('unexpected kubectl proxy startup response: ' + line)
    return 'http://127.0.0.1:' + match.group(1)


def main(argv=None):
    a = parse_args(argv)
    if os.geteuid() != 0 or not Path('/etc/5bsd-cloud-disposable').is_file():
        raise RuntimeError('root and disposable guest marker required')
    if not Path(a.crictl).is_file() or not os.access(a.crictl, os.X_OK):
        raise RuntimeError('executable crictl required')
    if run('hostname') != a.node:
        raise RuntimeError('local hostname must match the target node for CRI and lease inspection')
    if Path(a.lease_dir).is_symlink() or not Path(a.lease_dir).is_dir():
        raise RuntimeError('existing non-symlink CNI lease directory required')
    cri = [a.crictl, '--runtime-endpoint', a.runtime_endpoint, '--timeout', str(a.cri_timeout)+'s']
    node = json.loads(run('kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=90s', 'get', 'node', a.node, '-o', 'json'))
    if node.get('metadata', {}).get('name') != a.node or node.get('spec', {}).get('unschedulable') is not True or node.get('spec', {}).get('podCIDR') != str(a.pod_cidr):
        raise RuntimeError('target must be cordoned and have the requested PodCIDR')
    # Require the digest already cached before creating the Pod.
    images = json.loads(run(*cri, 'images', '-o', 'json'))['images']
    if not any(a.image in (x.get('repoDigests') or []) for x in images):
        raise RuntimeError('digest is not present in the CRI image inventory')
    token = uuid.uuid4().hex[:16]; name = '5bsd-linux-smoke-' + token; uid = None
    report = {'name': name, 'node': a.node, 'pod_cidr': str(a.pod_cidr), 'image': a.image, 'result': 'RUNNING'}
    proxy = subprocess.Popen(['kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', 'proxy', '--address=127.0.0.1', '--port=0'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        base = proxy_address(proxy); path = '/api/v1/namespaces/default/pods'
        def request(method, p, data=None):
            body = None if data is None else json.dumps(data).encode()
            req = urllib.request.Request(base+p, data=body, method=method, headers={'Content-Type': 'application/json'})
            with urllib.request.urlopen(req, timeout=90) as response: return json.load(response)
        try:
            pod = {'apiVersion':'v1','kind':'Pod','metadata':{'name':name,'namespace':'default','labels':{'5bsd-smoke':token}},'spec':{'nodeName':a.node,'restartPolicy':'Never','containers':[{'name':'probe','image':a.image,'imagePullPolicy':'Never'}]}}
            created = request('POST', path, pod); uid = created['metadata']['uid']; report['uid'] = uid
            deadline = time.monotonic() + a.timeout
            while True:
                current = request('GET', path+'/'+name)
                if current['metadata']['uid'] != uid: raise RuntimeError('pod UID changed')
                report['pod'] = current
                if current.get('status', {}).get('phase') == 'Running' and current['status'].get('podIP'): break
                if time.monotonic() >= deadline: raise RuntimeError('pod not running before deadline')
                time.sleep(5)
            ip = ipaddress.IPv4Address(current['status']['podIP'])
            if ip not in a.pod_cidr: raise RuntimeError('pod IP outside requested PodCIDR')
            items = json.loads(run(*cri, 'pods', '-o', 'json'))['items']
            owned = [x for x in items if x.get('metadata', {}).get('uid') == uid]
            if len(owned) != 1: raise RuntimeError('expected one owned CRI sandbox')
            sid = owned[0]['id']; report['sandbox'] = json.loads(run(*cri, 'inspectp', sid))['status']
            if report['sandbox']['id'] != sid or report['sandbox']['network']['ip'] != str(ip): raise RuntimeError('CRI sandbox identity or IP mismatch')
            report['result'] = 'RUNNING_OBSERVED'
        except Exception as exc:
            report['result'] = 'FAILED'; report['error'] = str(exc)
        finally:
            if not uid:
                try:
                    recovered = request('GET', path+'/'+name)
                    if recovered.get('metadata', {}).get('labels', {}).get('5bsd-smoke') != token: raise RuntimeError('ambiguous pod ownership')
                    uid = recovered['metadata']['uid']; report['recovered_uid'] = uid
                except urllib.error.HTTPError as exc:
                    if exc.code != 404: report['recovery_error'] = str(exc)
                except Exception as exc: report['recovery_error'] = str(exc)
            if uid:
                try:
                    report['delete'] = request('DELETE', path+'/'+name, {'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':uid},'gracePeriodSeconds':0})
                    deadline = time.monotonic() + a.cleanup_timeout
                    while True:
                        try: current = request('GET', path+'/'+name)
                        except urllib.error.HTTPError as exc:
                            if exc.code == 404: break
                            raise
                        if current['metadata']['uid'] != uid: raise RuntimeError('name reused during cleanup')
                        if time.monotonic() >= deadline: raise RuntimeError('pod deletion timed out')
                        time.sleep(5)
                    observed_ip = report.get('pod', {}).get('status', {}).get('podIP')
                    if not observed_ip: raise RuntimeError('pod IP not observed; lease cleanup cannot be verified')
                    observed_ip = str(ipaddress.IPv4Address(observed_ip))
                    wait_sandbox_cleanup(lambda: json.loads(run(*cri, 'pods', '-o', 'json'))['items'], lambda: (Path(a.lease_dir)/observed_ip).exists(), uid, report, timeout=a.cleanup_timeout)
                    report['cleanup'] = 'PASS'
                except Exception as exc:
                    report['cleanup'] = 'FAILED'; report['cleanup_error'] = str(exc)
    except Exception as exc:
        report['result'] = 'FAILED'; report['error'] = str(exc)
    finally:
        proxy.terminate()
        try: proxy.wait(timeout=10)
        except subprocess.TimeoutExpired: proxy.kill(); proxy.wait()
        proxy.stdout.close()
        print(json.dumps(report, indent=2), flush=True)
    if report.get('result') != 'RUNNING_OBSERVED' or report.get('cleanup') != 'PASS': return 1
    return 0


if __name__ == '__main__': raise SystemExit(main())
