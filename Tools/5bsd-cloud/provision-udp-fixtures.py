#!/usr/bin/env python3.12
"""Provision disposable UDP fixture Pods; credentials remain on the lab VMs."""
import argparse
import hashlib
import ipaddress
import json
from pathlib import Path
import re
import shlex
import subprocess
import time
import uuid

LABEL = '5bsd.io/udp-fixture-run'

def require(condition, message):
    if not condition: raise RuntimeError(message)

def sha(data): return hashlib.sha256(data).hexdigest()

def save(path, data):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, indent=2) + '\n')
    temporary.replace(path)

def image_metadata(path, target, reference):
    """Verify local build evidence, not registry availability or execution."""
    root = path.parent
    images = json.loads(path.read_text())
    build = json.loads((root/'build.json').read_text())
    require(build['state'] == 'PASS', 'fixture build has not passed')
    require(images['inputs_sha256'] == build['inputs_sha256'] and images['inputs_sha256'], 'input provenance mismatch')
    for name, digest in images['inputs_sha256'].items():
        require(sha(Path(name).read_bytes()) == digest, 'build input changed: ' + name)
    require(images.get('udp_tests') == 'PASS', 'UDP Go tests must have passed')
    tests = [c for c in build['commands'] if 'test' in c['argv']]
    require(tests and all(c['exit'] == 0 for c in build['commands']), 'missing or failed build commands')
    for command in build['commands']:
        for key in ('stdout', 'stderr'):
            name = command[key]
            require(Path(name).name == name and (root/name).is_file(), 'missing command evidence')
    item = images[target]
    require(re.fullmatch(r'sha256:[0-9a-f]{64}', item['manifest']), 'invalid manifest digest')
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.:/_-]*@sha256:[0-9a-f]{64}', reference), 'explicit digest image reference required')
    require(reference.rsplit('@', 1)[1] == item['manifest'], 'registry digest differs from selected artifact')
    binary = root/('udp-probe-' + target)
    require(re.fullmatch(r'[0-9a-f]{64}', item['udp_binary_sha256']), 'invalid executable digest')
    require(sha(binary.read_bytes()) == item['udp_binary_sha256'], 'fixture executable changed')
    oci = root/('oci-' + target)
    def blob(digest):
        require(re.fullmatch(r'sha256:[0-9a-f]{64}', digest), 'invalid OCI blob digest')
        data = (oci/'blobs/sha256'/digest[7:]).read_bytes()
        require(sha(data) == digest[7:], 'OCI blob changed')
        return data
    manifest = json.loads(blob(item['manifest']))
    config = json.loads(blob(manifest['config']['digest']))
    require(config['os'] == target and config['architecture'] == 'amd64', 'OCI platform mismatch')
    import io, tarfile, gzip
    require(len(manifest['layers']) == 1, 'expected single-layer maintained fixture')
    raw = gzip.decompress(blob(manifest['layers'][0]['digest']))
    require(config['rootfs']['diff_ids'] == ['sha256:' + sha(raw)], 'OCI layer content mismatch')
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        members = [m for m in archive.getmembers() if m.name == 'udp-probe']
        require(len(members) == 1 and members[0].isfile() and members[0].mode == 0o755, 'missing fixture executable')
        require(sha(archive.extractfile(members[0]).read()) == item['udp_binary_sha256'], 'image executable mismatch')
    return {'target': target, 'reference': reference, 'binary_sha256': item['udp_binary_sha256'],
            'images_sha256': sha(path.read_bytes()), 'build_sha256': sha((root/'build.json').read_bytes())}

class Provisioner:
    def __init__(self, args, config, record=None):
        self.args, self.config = args, config
        self.record = record or {'run_id': uuid.uuid4().hex, 'state': 'RUNNING', 'config': config, 'pods': [], 'cleanup': []}
        self.kubectl = ['sudo', '-n', 'kubectl', '--kubeconfig=' + config['kubeconfig'], '--request-timeout=30s', '-n', config['namespace']]
    def persist(self): save(self.args.work/'provision.json', self.record)
    def command(self, target, argv, data=None):
        c = self.config[target]
        directory = Path(c['directory'])
        key = c.get('key', str(directory/'id_ed25519'))
        ssh = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', 'UserKnownHostsFile=' + str(directory/'known_hosts'), '-o', 'ConnectTimeout=30',
               '-i', key, '-p', str(c['port']), ('tester' if target == 'cp' else 'root') + '@127.0.0.1', shlex.join(argv)]
        entry = {'target': target, 'argv': argv}
        self.record.setdefault('commands', []).append(entry); self.persist()
        try:
            result = subprocess.run(ssh, input=json.dumps(data) if data is not None else None,
                                    text=True, capture_output=True, timeout=self.args.timeout)
            entry.update(stdout=result.stdout, stderr=result.stderr, exit=result.returncode)
            self.persist(); require(result.returncode == 0, 'remote command failed; see provision.json')
            return result.stdout
        except subprocess.TimeoutExpired as error:
            def text(value): return value.decode(errors='replace') if isinstance(value, bytes) else value
            entry.update(error='deadline', stdout=text(error.stdout), stderr=text(error.stderr)); self.persist()
            raise RuntimeError('remote command deadline') from error
    def api(self, argv, data=None):
        value = self.command('cp', self.kubectl + argv, data)
        return json.loads(value) if value.strip() else None
    def get(self, resource, name): return self.api(['get', resource, name, '-o', 'json', '--ignore-not-found=true'])
    def preflight(self):
        self.command('cp', ['test', '-f', '/etc/5bsd-cloud-disposable'])
        self.command('worker', ['test', '-f', '/tests/5bsd-cloud-disposable'])
        node = self.get('node', self.config['node']['name'])
        require(node and node['metadata']['uid'] == self.config['node']['uid'], 'worker UID mismatch')
        require(node['status']['nodeInfo']['operatingSystem'] == 'freebsd', 'actual FreeBSD worker required')
        labels = node['metadata']['labels']
        require(labels.get('kubernetes.io/os') == 'freebsd' and labels.get('kubernetes.io/hostname'), 'worker identity labels missing')
        require(any(c['type'] == 'Ready' and c['status'] == 'True' for c in node['status']['conditions']), 'worker not Ready')
        require(not node['spec'].get('unschedulable', False), 'worker unschedulable')
        require(self.get('namespace', self.config['namespace']), 'existing namespace required')
        if self.config.get('runtime_class'):
            require(self.get('runtimeclass', self.config['runtime_class']), 'existing runtime class required')
        digest = self.command('worker', ['sha256', '-q', '/usr/local/bin/kube-proxy']).strip()
        require(digest == self.config['node']['proxy_sha256'], 'proxy hash mismatch')
        self.record['node'] = node; self.persist()
    def manifest(self, role):
        name = 'udp-fixture-' + self.record['run_id'][:16] + '-' + role.replace('_', '-')
        container = {'name': 'probe', 'image': self.record['image']['reference'], 'imagePullPolicy': 'Always',
                     'terminationMessagePath': '/tmp/termination-log',
                     'securityContext': {'runAsUser': 1000, 'runAsGroup': 1000, 'runAsNonRoot': True}}
        if role == 'client':
            container.update(command=['/probe', 'serve'], readinessProbe={'httpGet': {'path': '/', 'port': 8080}, 'timeoutSeconds': 10, 'periodSeconds': 5})
        else:
            container.update(command=['/udp-probe', 'serve', '--address', '0.0.0.0', '--port', str(self.config['port']), '--tag', 'A' if role == 'backend_a' else 'B'],
                             readinessProbe={'tcpSocket': {'port': self.config['port']}, 'timeoutSeconds': 10, 'periodSeconds': 5})
        spec = {'nodeSelector': {'kubernetes.io/os': 'freebsd', 'kubernetes.io/hostname': self.record['node']['metadata']['labels']['kubernetes.io/hostname']},
                'tolerations': [{'key': '5bsd.io/os', 'operator': 'Equal', 'value': 'freebsd', 'effect': 'NoSchedule'}],
                'restartPolicy': 'Never', 'automountServiceAccountToken': False, 'containers': [container]}
        if self.config.get('runtime_class'): spec['runtimeClassName'] = self.config['runtime_class']
        return {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': {'name': name, 'namespace': self.config['namespace'], 'labels': {LABEL: self.record['run_id']}}, 'spec': spec}
    def owned(self, pod, item):
        require(pod['metadata']['name'] == item['name'] and pod['metadata'].get('namespace') == self.config['namespace'], 'Pod identity mismatch')
        require(pod['metadata'].get('labels', {}).get(LABEL) == self.record['run_id'], 'foreign Pod label')
        require(pod['metadata'].get('uid') and (not item.get('uid') or pod['metadata']['uid'] == item['uid']), 'Pod UID replaced')
    def ready(self, item):
        deadline = time.monotonic() + self.args.timeout
        while True:
            pod = self.get('pod', item['name']); require(pod, 'created Pod disappeared')
            self.owned(pod, item)
            require(not pod['metadata'].get('deletionTimestamp'), 'Pod terminating')
            status = pod.get('status', {})
            require(status.get('phase') not in ('Failed', 'Succeeded'), 'fixture exited')
            if status.get('phase') == 'Running' and any(c['type'] == 'Ready' and c['status'] == 'True' for c in status.get('conditions', [])):
                require(pod['spec']['nodeName'] == self.config['node']['name'], 'fixture on wrong worker')
                require(not pod['spec'].get('hostNetwork', False), 'host network forbidden')
                require(pod['spec']['containers'][0]['image'] == self.record['image']['reference'], 'fixture image changed')
                ipaddress.IPv4Address(status['podIP'])
                digest = self.command('cp', self.kubectl + ['exec', item['name'], '--', '/udp-probe', 'identity']).strip()
                require(digest == self.record['image']['binary_sha256'], 'fixture executable identity mismatch')
                # Re-read after exec to reject Pod replacement during identity collection.
                self.owned(self.get('pod', item['name']), item)
                item['observed'] = pod; self.persist(); return pod
            require(time.monotonic() < deadline, 'Pod readiness deadline')
            time.sleep(2)
    def provision(self):
        try:
            self.record['image'] = image_metadata(Path(self.config['images']), self.config['target'], self.config['image'])
            self.persist(); self.preflight()
            for role in ('client', 'backend_a', 'backend_b'):
                obj = self.manifest(role)
                item = {'role': role, 'name': obj['metadata']['name'], 'uid': None, 'intent': obj}
                self.record['pods'].append(item); self.persist()
                pod = self.api(['create', '-f', '-', '-o', 'json'], obj)
                self.owned(pod, item); item['uid'] = pod['metadata']['uid']; self.persist()
            fixture = {'namespace': self.config['namespace'], 'port': self.config['port'], 'source_port': self.config['source_port'], 'worker': self.config['node']}
            addresses = []
            for item in self.record['pods']:
                pod = self.ready(item); addresses.append(pod['status']['podIP'])
                fixture[item['role']] = {'name': item['name'], 'uid': item['uid']}
            require(len(set(addresses)) == 3, 'distinct fixture Pod IPs required')
            fixture['client'].update(executable='/udp-probe', binary_sha256=self.record['image']['binary_sha256'])
            self.record['state'] = 'READY'; self.persist()
            save(self.args.work/'fixture.json', fixture)
        except BaseException as error:
            self.record.update(state='FAIL', error=type(error).__name__ + ': ' + str(error)); self.persist()
            self.cleanup(); raise
    def cleanup(self):
        (self.args.work/'fixture.json').unlink(missing_ok=True)
        failed = False
        for item in reversed(self.record['pods']):
            evidence = {'name': item['name']}; self.record['cleanup'].append(evidence)
            try:
                pod = self.get('pod', item['name'])
                if pod:
                    self.owned(pod, item)
                    if not item['uid']:
                        item['uid'] = pod['metadata']['uid']; item['recovered_uid'] = True; self.persist()
                    uri = '/api/v1/namespaces/' + self.config['namespace'] + '/pods/' + item['name']
                    self.api(['delete', '--raw', uri, '-f', '-'], {'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': item['uid']}})
                    deadline = time.monotonic() + self.args.timeout
                    while True:
                        current = self.get('pod', item['name'])
                        if not current: break
                        self.owned(current, item)
                        require(time.monotonic() < deadline, 'Pod deletion deadline')
                        time.sleep(2)
                evidence['result'] = 'ABSENT'
            except Exception as error:
                failed = True; evidence.update(result='FAIL', error=str(error))
            self.persist()
        self.record['cleanup_result'] = 'FAIL' if failed else 'PASS'
        if self.record['state'] != 'FAIL': self.record['state'] = 'CLEANUP_FAILED' if failed else 'CLEANED'
        self.persist()
        return not failed

def validate(config):
    for key in ('namespace',):
        require(re.fullmatch(r'[a-z0-9]([-a-z0-9]*[a-z0-9])?', config[key]) and len(config[key]) <= 63, 'invalid ' + key)
    require(config['target'] in ('freebsd', 'linux'), 'select native freebsd or linux image')
    require(1024 <= config['port'] <= 65535 and 1024 <= config['source_port'] <= 65502, 'invalid fixture ports')
    require(config['node']['name'] and config['node']['uid'], 'explicit node identity required')
    require(re.fullmatch(r'[0-9a-f]{64}', config['node']['proxy_sha256']), 'proxy hash required')
    require(config['kubeconfig'].startswith('/') and '\n' not in config['kubeconfig'], 'absolute remote kubeconfig required')
    for key in ('cp', 'worker'):
        c = config[key]
        require(Path(c['directory']).resolve().is_relative_to('/usr/obj'), 'lab directories must be under /usr/obj')
        require(1 <= c['port'] <= 65535, 'invalid SSH port')
        if 'key' in c: require(Path(c['key']).resolve().is_relative_to('/usr/obj'), 'lab key must be under /usr/obj')
    require(Path(config['images']).resolve().is_relative_to('/usr/obj'), 'build metadata must be under /usr/obj')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--cleanup', action='store_true')
    parser.add_argument('--timeout', type=int, default=180)
    args = parser.parse_args(); args.work = args.work.resolve()
    require(args.work.is_relative_to('/usr/obj') and 1 <= args.timeout <= 1800, 'new /usr/obj work directory and bounded timeout required')
    if args.cleanup:
        record = json.loads((args.work/'provision.json').read_text()); validate(record['config'])
        return 0 if Provisioner(args, record['config'], record).cleanup() else 1
    require(args.config and not args.work.exists(), 'config and fresh work directory required')
    config = json.loads(args.config.read_text()); validate(config)
    args.work.mkdir(mode=0o700, parents=True)
    Provisioner(args, config).provision()
    return 0

if __name__ == '__main__': raise SystemExit(main())
