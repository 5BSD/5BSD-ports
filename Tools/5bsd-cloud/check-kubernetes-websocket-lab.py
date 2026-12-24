#!/usr/bin/env python3.12
"""Qualify stock kubectl WebSocket exec against retained native/Linux lab pods."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time


def transport_evidence(stderr, protocol='v5.channel.k8s.io'):
    # Retain only response status and allowlisted upgrade headers, never request
    # headers, credentials or an entire verbose kubectl transcript.
    responses = []
    for match in re.finditer(r'"Response"[^\n]*status="([^"]+)"[^\n]*headers=<\n(.*?)\n\s*>', stderr, re.S):
        headers = {}
        for line in match[2].splitlines():
            key, sep, value = line.strip().partition(':')
            if sep and key.lower() in ('upgrade', 'connection', 'sec-websocket-protocol'):
                headers[key.lower()] = value.strip()
        responses.append({'status': match[1], 'headers': headers})
    upgrades = [r for r in responses if r['status'] == '101 Switching Protocols']
    fallback = 'RemoteCommand fallback' in stderr or 'fallback to secondary dialer' in stderr
    ok = len(upgrades) == 1 and not fallback
    if ok:
        h = upgrades[0]['headers']
        ok = (h.get('upgrade', '').lower() == 'websocket'
              and h.get('sec-websocket-protocol') == protocol
              and 'upgrade' in [x.strip().lower() for x in h.get('connection', '').split(',')])
    return {'responses': responses, 'fallback': fallback, 'expected_protocol': protocol, 'websocket_verified': ok, 'websocket_v5_verified': ok and protocol == 'v5.channel.k8s.io'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('work', 'control-plane', 'worker'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--prefix', required=True)
    parser.add_argument('--mode', choices=('exec', 'port-forward'), default='exec')
    args = parser.parse_args()
    work = args.work.resolve()
    if work.exists() or not all(p.resolve().is_relative_to('/usr/obj') for p in (work, args.control_plane, args.worker)):
        parser.error('new evidence directory and fixture inputs under /usr/obj required')
    if not re.fullmatch('[a-z][a-z0-9-]{0,35}', args.prefix):
        parser.error('short lab pod prefix required')
    work.mkdir()
    report = {'result': 'RUNNING', 'scope': 'stock API-server WebSocket v5 exec, stdout and exit status; no stdin/TTY/attach/port-forward qualification',
              'mode': args.mode, 'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'cases': []}
    if args.mode == 'port-forward':
        report['scope'] = 'stock API-server WebSocket tunneled TCP port-forward, HTTP identity and listener cleanup; not Service routing or NetworkPolicy'
    def save():
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    def ssh(directory, port, user, command, data=None):
        base = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=45', '-o', 'StrictHostKeyChecking=yes',
                '-o', 'UserKnownHostsFile=' + str(directory / 'known_hosts'), '-i', str(args.control_plane / 'id_ed25519'),
                '-p', str(port), user + '@127.0.0.1']
        return subprocess.run(base + [shlex.join(command)], input=data, capture_output=True, text=True, timeout=180)
    def cp(command, data=None):
        return ssh(args.control_plane, 22240, 'tester', command, data)
    def checked(result):
        if result.returncode:
            raise RuntimeError('preflight/observation command failed: exit ' + str(result.returncode) + ': ' + result.stderr[-1500:])
        return result.stdout
    k = ['sudo', 'timeout', '-k', '5', '120', 'kubectl', '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=90s']
    def get_pod(name):
        return json.loads(checked(cp(k + ['-n', 'cloud-test', 'get', 'pod', name, '-o', 'json'])))
    def identity(pod):
        cs = next((x for x in pod.get('status', {}).get('containerStatuses', []) if x['name'] == 'server'), None)
        if cs is None:
            raise RuntimeError('fixture lacks server container status: ' + json.dumps({
                'name': pod['metadata']['name'], 'uid': pod['metadata']['uid'],
                'deletionTimestamp': pod['metadata'].get('deletionTimestamp'),
                'status': pod.get('status', {})}))
        return {'uid': pod['metadata']['uid'], 'node': pod['spec']['nodeName'], 'container_id': cs['containerID'],
                'image_id': cs['imageID'], 'restarts': cs['restartCount'], 'running': 'running' in cs['state'], 'ready': cs['ready']}
    def nodes_ready():
        nodes = json.loads(checked(cp(k + ['get', 'nodes', '-o', 'json'])))
        result = {n['metadata']['name']: any(c['type'] == 'Ready' and c['status'] == 'True' for c in n['status']['conditions']) for n in nodes['items']}
        if not result.get('5bsd-worker') or not result.get('linux-control-plane'):
            raise RuntimeError('both fixture nodes must be Ready: ' + str(result))
        return result
    save()
    try:
        checked(cp(['test', '-f', '/etc/5bsd-cloud-disposable']))
        checked(ssh(args.worker, 22241, 'root', ['test', '-f', '/tests/5bsd-cloud-disposable']))
        report['host_uptime'] = checked(subprocess.run(['uptime'], capture_output=True, text=True)).strip()
        report['guest_uptime'] = checked(cp(['uptime'])).strip()
        kubectl = checked(cp(['sudo', 'which', 'kubectl'])).strip()
        if not re.fullmatch(r'/[a-zA-Z0-9_./-]+', kubectl):
            raise RuntimeError('invalid kubectl executable path')
        k[k.index('kubectl')] = kubectl
        report['kubectl_sha256'] = checked(cp(['sha256sum', kubectl])).strip()
        report['versions'] = json.loads(checked(cp(k + ['version', '-o', 'json'])))
        report['runtime_hashes'] = checked(ssh(args.worker, 22241, 'root', ['sha256', '-r', '/usr/local/bin/kubelet', '/usr/local/bin/crio', '/usr/local/bin/ocijail', '/usr/local/bin/conmon']))
        report['nodes_before'] = nodes_ready()
        save()
        for kind, abi in (('native', 'freebsd'), ('linux', 'linux')):
            name = args.prefix + '-' + kind + '-allowed'
            before = identity(get_pod(name))
            if before['node'] != '5bsd-worker' or not before['running'] or not before['ready']:
                raise RuntimeError('retained fixture is not running/ready on the 5BSD worker')
            if args.mode == 'port-forward':
                helper = Path(__file__).with_name('kubernetes-port-forward-guest.py')
                helper_source = helper.read_text()
                case = {'pod': name, 'abi': abi, 'before': before,
                        'helper_sha256': hashlib.sha256(helper_source.encode()).hexdigest()}
                report['cases'].append(case)
                save()
                result = cp(['sudo', 'timeout', '-k', '10', '150', 'python3', '-', kubectl, name], helper_source)
                forwarded = json.loads(checked(result))
                transport = transport_evidence(forwarded.pop('transport_stderr'), 'SPDY/3.1+portforward.k8s.io')
                case.update(forward=forwarded, transport=transport)
                save()
                after = identity(get_pod(name))
                case['after'] = after
                responses = forwarded.get('responses', [])
                case['checks'] = {
                    'transport': transport['websocket_verified'],
                    'three_http_responses': len(responses) == 3,
                    'response_identity': len(responses) == 3 and all(r['status'] == 200 and r['body'].get('os') == abi
                        and r['body'].get('uid') == 1000 and r['body'].get('hostname') == name for r in responses),
                    'forwarder_stopped': forwarded['forwarder_stopped'],
                    'listener_closed': forwarded['listener_closed'],
                    'no_probe_error': 'error' not in forwarded and not forwarded.get('forced_kill', False),
                    'fixture_unchanged': before == after}
                case['result'] = 'PASS' if all(case['checks'].values()) else 'FAIL'
                save()
                if case['result'] != 'PASS':
                    raise RuntimeError(kind + ' port-forward failed; inspect structured evidence')
                continue
            for label, command, expected_code, expected_stdout in (
                ('stdout', ['/nnp'], 0, 'uid=1000 euid=1000 nnp=2\n'),
                ('exit-status', ['/probe', 'exit', '37'], 37, 'probe exit 37 os=' + abi + '\n')):
                case = {'pod': name, 'abi': abi, 'check': label, 'before': before}
                report['cases'].append(case)
                save()
                started = time.monotonic()
                result = cp(['sudo', 'timeout', '-k', '5', '120', 'env', 'KUBECTL_REMOTE_COMMAND_WEBSOCKETS=true',
                             kubectl, '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=90s', '-v=8',
                             '-n', 'cloud-test', 'exec', name, '-c', 'server', '--'] + command)
                case.update(elapsed_seconds=round(time.monotonic() - started, 3), exit_code=result.returncode,
                            stdout=result.stdout, transport=transport_evidence(result.stderr))
                # Persist stream evidence before the subsequent API observation.
                save()
                after = identity(get_pod(name))
                case['after'] = after
                case['checks'] = {'transport': case['transport']['websocket_v5_verified'], 'exit_code': result.returncode == expected_code,
                                  'stdout': result.stdout == expected_stdout, 'fixture_unchanged': before == after}
                case['result'] = 'PASS' if all(case['checks'].values()) else 'FAIL'
                save()
                if case['result'] != 'PASS':
                    raise RuntimeError(kind + ' ' + label + ' failed; inspect structured evidence')
        report['nodes_after'] = nodes_ready()
        report['result'] = 'PASS'
    except subprocess.TimeoutExpired:
        report.update(result='OBSERVATION_TIMEOUT', error='Observation deadline expired; inspect existing remote command before rerunning. No VM or service restart was requested.')
    except Exception as exc:
        report.update(result='FAIL', error=str(exc))
    save()
    print(json.dumps(report, indent=2))
    return report['result'] != 'PASS'


if __name__ == '__main__':
    raise SystemExit(main())
