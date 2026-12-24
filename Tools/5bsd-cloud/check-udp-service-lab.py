#!/usr/bin/env python3.12
"""IPv4 UDP A->empty->B qualification against explicitly provisioned lab Pods.

Creates only this run's Service and EndpointSlices. Uses credentials only on
an identified control-plane VM. No PF writes, state flushes or fixture mutation.
"""
import argparse
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import selectors
import queue
import threading
import shlex
import signal
import subprocess
import time
import uuid

RUN_LABEL = '5bsd.org/udp-qualification'


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def drop_packets(rules, address, port):
    """Sum only exact unrestricted incoming/outgoing UDP frontend drop rules."""
    pattern = re.compile(r'^(?:@\d+\s+)?block drop (in|out) quick inet proto udp from any to '
                         + re.escape(address) + r' port = ' + str(port) + r'\s*$')
    found = {}
    lines = rules.splitlines()
    for index, line in enumerate(lines):
        match = pattern.fullmatch(line.strip())
        if not match:
            continue
        direction = match.group(1)
        require(direction not in found, 'duplicate frontend drop direction')
        counter = None
        for following in lines[index + 1:index + 5]:
            if re.match(r'\s*(?:@\d+\s+)?(?:match|pass|block|anchor)\b', following):
                break
            packet = re.search(r'\bPackets:\s*(\d+)\b', following)
            if packet:
                counter = int(packet.group(1)); break
        require(counter is not None, 'matching drop rule lacks packet counter')
        found[direction] = counter
    require(set(found) == {'in', 'out'}, 'both exact frontend drop rules required')
    return sum(found.values())


def endpoint_rules(rules, address, port, backend, target_port):
    destination = re.compile(r'^\s*(?:@\d+\s+)?match in inet proto udp from any to ' + re.escape(address)
                             + r' port = ' + str(port) + r'\s+rdr-to '
                             + re.escape(backend) + r' port ' + str(target_port) + r'(?:\s|$)')
    return any(destination.search(line) for line in rules.splitlines())



def inventory_time(value):
    require(isinstance(value, dict) and type(value.get('seconds')) is int and value['seconds'] >= 0
            and type(value.get('nanoseconds')) is int and 0 <= value['nanoseconds'] < 1000000000,
            'invalid collector monotonic timestamp')
    return value['seconds'] + value['nanoseconds'] / 1e9


def correlate_states(inventory, source, frontend, backend, protocol=17):
    """Read-only exact original-tuple correlation; never authorizes deletion."""
    require(type(inventory.get('schema_version')) is int and inventory.get('schema_version') == 1 and inventory.get('collector') == '5bsd-pf-state-inventory-v1'
            and inventory.get('complete') is True and inventory.get('clock') == 'guest-monotonic',
            'incomplete or unsupported typed inventory')
    start, end = (inventory_time(inventory[k]) for k in ('collection_started', 'collection_finished'))
    require(end >= start, 'collector clock reversed')
    states = inventory.get('states')
    require(isinstance(states, list) and len(states) <= 65536, 'unbounded state inventory')
    matches, ambiguous, identities = [], [], set()
    for state in states:
        identity = (state.get('id'), state.get('creator_id'))
        require(all(isinstance(v, str) and re.fullmatch(pattern, v) and int(v, 16) != 0
                    for v, pattern in zip(identity, ('[0-9a-f]{16}', '[0-9a-f]{8}'))), 'invalid state identity')
        require(identity not in identities, 'duplicate state identity'); identities.add(identity)
        require(type(state.get('protocol')) is int and 0 <= state['protocol'] <= 255, 'invalid state protocol')
        if state['protocol'] != protocol: continue
        wire, stack = state.get('wire'), state.get('stack')
        for key in (wire, stack):
            require(isinstance(key, dict) and isinstance(key.get('addresses'), list)
                    and isinstance(key.get('ports'), list) and len(key['addresses']) == len(key['ports']) == 2,
                    'invalid state keys')
            require(all(type(port) is int and 0 <= port <= 65535 for port in key['ports']), 'invalid state port')
            require(key.get('family') in (4, 6) and all(ipaddress.ip_address(a).version == key['family'] for a in key['addresses']), 'invalid state address family')
        if not any(frontend == [key['addresses'][i], key['ports'][i]] for key in (wire, stack) for i in (0, 1)):
            continue
        if state.get('direction') not in ('in', 'out') or any(key.get('family') != 4 or key.get('rdomain') != 0 for key in (wire, stack)):
            ambiguous.append({'id': identity[0], 'creator_id': identity[1], 'reason': 'direction/family/routing-domain unresolved'})
            continue
        original, translated, src, dst = (wire, stack, 0, 1) if state['direction'] == 'in' else (stack, wire, 1, 0)
        if [original['addresses'][src], original['ports'][src]] != source or [original['addresses'][dst], original['ports'][dst]] != frontend:
            continue
        for field in ('age_seconds', 'expires_in_seconds', 'timeout_class'):
            require(type(state.get(field)) is int and 0 <= state[field] <= 0xffffffff, 'invalid state lifetime metadata')
        matches.append({'state': state, 'former_backend': [translated['addresses'][dst], translated['ports'][dst]] == backend,
                        'expiry_interval_guest_monotonic': [max(0, start + state['expires_in_seconds'] - 1), end + state['expires_in_seconds'] + 1],
                        'creation_interval_guest_monotonic': [max(0, start - state['age_seconds'] - 1), end - state['age_seconds'] + 1]})
    return {'collection_interval_guest_monotonic': [start, end], 'matches': matches, 'ambiguous': ambiguous,
            'classification': 'ambiguous' if ambiguous or len(matches) > 1 else 'matched' if matches else 'absent',
            'state_invalidation_verified': False, 'atomic_with_rules': False}


def retained_former_state(before, after):
    # A missing/ambiguous state is never positive invalidation proof. Require
    # unchanged full keys/direction/identity AND compatible creation intervals.
    if before['classification'] != 'matched' or after['classification'] != 'matched': return False
    old, new = before['matches'][0], after['matches'][0]
    if not old['former_backend'] or not new['former_backend'] or new['state']['expires_in_seconds'] == 0: return False
    fields = ('id', 'creator_id', 'direction', 'wire', 'stack')
    if any(old['state'][k] != new['state'][k] for k in fields): return False
    if after['collection_interval_guest_monotonic'][0] < before['collection_interval_guest_monotonic'][1]: return False
    a, b = old['creation_interval_guest_monotonic'], new['creation_interval_guest_monotonic']
    return max(a[0], b[0]) <= min(a[1], b[1])



class BoundedDiagnostics:
    """Continuously drain stderr separately; retain at most one MiB per client."""
    def __init__(self, stream, lab, source_port, limit=1024 * 1024):
        self.stream, self.lab, self.limit = stream, lab, limit
        self.label = 'client-stderr-' + str(source_port)
        self.received = self.retained = 0
        self.error = None
        self.thread = threading.Thread(target=self._drain, name='udp-stderr', daemon=True)
        self.thread.start()

    def _drain(self):
        try:
            while True:
                data = os.read(self.stream.fileno(), 8192)
                if not data: break
                self.received += len(data)
                keep = data[:max(0, self.limit - self.retained)]
                if keep and self.error is None:
                    try:
                        self.lab.evidence(self.label, keep.decode(errors='replace'))
                        self.retained += len(keep)
                    except Exception as error:
                        self.error = str(error)
                        # Continue draining even when evidence storage fails.
        except Exception as error:
            self.error = str(error)
        finally:
            self.stream.close()

    def finish(self, timeout):
        self.thread.join(timeout=timeout)
        metadata = {'received_bytes': self.received, 'retained_bytes': self.retained,
                    'limit_bytes': self.limit, 'truncated': self.received > self.limit,
                    'drained_to_eof': not self.thread.is_alive(), 'error': self.error}
        self.lab.evidence(self.label + '-metadata', json.dumps(metadata))
        require(metadata['drained_to_eof'] and not self.error and not metadata['truncated'],
                'client stderr capture incomplete or exceeded bound')


class Client:
    def __init__(self, lab, destination, port, source_port, mode='client'):
        self.lab = lab
        self.source_port = source_port
        self.destination, self.port = destination, port
        self.buffer = b''
        self.records = []
        # The static fixture closes its socket at EOF and enforces a hard
        # lifetime internally even if SSH/kubectl disappears.
        argv = lab.kubectl + ['exec', '-i', lab.fixture['client']['name'], '--',
                             lab.fixture['client']['executable'], mode,
                             '--destination', destination, '--port', str(port),
                             '--source-address', lab.pods['client']['status']['podIP'],
                             '--source-port', str(source_port), '--timeout', str(getattr(lab, "client_probe_timeout", lab.args.probe_timeout)),
                             '--lifetime', '1800']
        self.proc = subprocess.Popen(lab.ssh('cp', argv), stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        stderr_stream = self.proc.stderr
        # communicate() must not compete with the dedicated stderr reader.
        self.proc.stderr = None
        self.diagnostics = BoundedDiagnostics(stderr_stream, lab, source_port)
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.proc.stdout, selectors.EVENT_READ)
        lab.clients.append(self)

    def line(self, timeout):
        deadline = time.monotonic() + timeout
        while b'\n' not in self.buffer:
            remaining = deadline - time.monotonic()
            require(remaining > 0 and self.selector.select(remaining), 'persistent client response deadline')
            data = os.read(self.proc.stdout.fileno(), 65536)
            require(data, 'persistent client exited before phase response')
            self.buffer += data
            require(len(self.buffer) <= 64 * 1024, 'oversized client output')
        line, self.buffer = self.buffer.split(b'\n', 1)
        self.lab.evidence('client-lines-' + str(self.source_port), line.decode(errors='replace'))
        return json.loads(line)

    def probe(self, phase, expect, tag=None, record=True):
        command = {'phase': phase, 'expect': expect}
        if tag:
            command['tag'] = tag
        self.proc.stdin.write((json.dumps(command) + '\n').encode()); self.proc.stdin.flush()
        result = self.line(self.lab.args.command_timeout)
        self.records.append(result)
        if record:
            self.lab.report['probes'].append(result); self.lab.save()
        require(result.get('phase') == phase and result.get('expect') == expect, 'client phase mismatch')
        require(result.get('source') == [self.lab.pods['client']['status']['podIP'], self.source_port], 'client source tuple changed')
        require(result.get('destination') == [self.destination, self.port], 'client destination mismatch')
        require(re.fullmatch('[0-9a-f]{32}', result.get('token', '')) is not None, 'missing request token')
        observed = result.get('observed')
        require(observed in ('reply', 'timeout', 'unexpected_reply', 'socket_error', 'unexpected_datagrams'), 'unknown client observation')
        computed = 'PASS' if observed == expect and (expect == 'timeout' or result.get('tag') == tag) else 'FAIL'
        require(result.get('result') == computed, 'inconsistent client verdict')
        return result

    def close(self):
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close(); self.proc.stdin = None
            output, _ = self.proc.communicate(timeout=self.lab.args.command_timeout)
            raw = self.buffer + output
            self.lab.evidence('client-close-' + str(self.source_port), raw.decode(errors='replace'))
            records = [json.loads(line) for line in raw.splitlines() if line]
            require(len(records) == 1 and records[0].get('event') == 'summary', 'client termination summary absent or unexpected trailing stdout')
            require(type(records[-1].get('probes')) is int and records[-1]['probes'] == len(self.records), 'client probe count mismatch')
            failures = sum(r.get('result') != 'PASS' for r in self.records)
            require(type(records[-1].get('failures')) is int and records[-1]['failures'] == failures, 'client failure count mismatch')
            require(records[-1].get('result') == ('FAIL' if failures else 'PASS'), 'client summary verdict mismatch')
            require(self.proc.returncode == (1 if failures else 0), 'client transport/exit does not match verified summary')
        except Exception as error:
            partial = getattr(error, "stdout", b"") or b""
            if isinstance(partial, str): partial = partial.encode()
            self.lab.evidence("client-close-partial-" + str(self.source_port), (self.buffer + partial).decode(errors="replace"))
            # Stop only the local SSH child. Remote process closure is NOT
            # claimed; its hard deadline remains the last-resort bound.
            if self.proc.poll() is None: self.proc.kill()
            tail, _ = self.proc.communicate()
            self.lab.evidence("client-close-tail-" + str(self.source_port), tail.decode(errors="replace"))
            raise
        finally:
            self.selector.close()
            self.diagnostics.finish(min(self.lab.args.command_timeout, 5))



class ContinuousFlow:
    """One thread owns the socket protocol; main thread submits serialized barriers.

    Bounds are controller monotonic timestamps, not claimed wire timestamps.
    The conservative gap upper bound spans previous command start to current
    response completion; a stalled SSH cannot quietly qualify continuity.
    """
    def __init__(self, client, interval=1.0, max_gap=5.0, lifetime=1500, limit=1600):
        self.client = client
        self.interval, self.max_gap = interval, max_gap
        self.lifetime, self.limit = lifetime, limit
        self.commands = queue.Queue(maxsize=1)
        self.stopping = threading.Event()
        self.records, self.error = [], None
        self.establishment = None
        self.observation_clock = time.monotonic
        self.stage_name, self.expect, self.tag = 'transition', 'reply', 'A'
        self.thread = threading.Thread(target=self._run, name='udp-flow', daemon=True)
        self.started = time.monotonic()
        self.thread.start()

    def _observe(self, phase, expect, tag, qualifying, warmup=False):
        require(len(self.records) < self.limit, 'continuous flow record limit reached')
        start = self.observation_clock()
        result = self.client.probe(phase, expect, tag, record=False)
        end = self.observation_clock()
        if warmup:
            self.establishment = {'command_started_monotonic': start, 'response_finished_monotonic': end,
                                  'establishment_seconds': end-start, 'qualifying': False, 'probe': result}
            self.client.lab.evidence('continuous-flow-establishment', json.dumps(self.establishment))
            require(result.get('result') == 'PASS' and result.get('observed') == 'reply', 'connection establishment probe failed')
            return result
        require(self.establishment is not None, 'connection warm-up required before continuity')
        gap = end - (self.records[-1]['command_started_monotonic'] if self.records else start)
        self.records.append({'command_started_monotonic': start,
                             'response_finished_monotonic': end,
                             'send_gap_upper_bound_seconds': gap,
                             'qualifying': qualifying, 'stage': self.stage_name, 'probe': result})
        self.client.lab.evidence('continuous-flow', json.dumps(self.records[-1]) + '\n')
        require(gap <= self.max_gap, 'continuous flow observation gap exceeded budget')
        require(result.get('observed') not in ('socket_error', 'unexpected_reply', 'unexpected_datagrams'),
                'continuous flow transport/protocol failure')
        return result

    def _run(self):
        next_probe = time.monotonic() + self.interval
        try:
            while not self.stopping.is_set():
                require(time.monotonic() - self.started < self.lifetime, 'continuous flow lifetime exhausted')
                try:
                    item = self.commands.get(timeout=max(0, next_probe-time.monotonic()))
                except queue.Empty:
                    item = None
                if self.stopping.is_set(): break
                if item:
                    kind, payload, done, answer = item
                    try:
                        if kind == 'warmup':
                            require(self.establishment is None, 'connection warm-up already completed')
                            answer.append(self._observe('connection-warmup', 'reply', payload[0], False, warmup=True))
                        elif kind == 'stage':
                            self.stage_name, self.expect, self.tag = payload
                            answer.append(None)
                        else:
                            answer.append(self._observe(*payload, self.stage_name != 'transition'))
                    except Exception as error:
                        answer.append(error)
                        raise
                    finally:
                        done.set()
                elif self.establishment is not None:
                    self._observe('flow-' + str(len(self.records)), self.expect, self.tag,
                                  self.stage_name != 'transition')
                next_probe = time.monotonic() + self.interval
        except Exception as error:
            self.error = str(error)

    def _request(self, kind, payload):
        done, answer = threading.Event(), []
        require(self.thread.is_alive() and not self.error, self.error or 'continuous flow stopped')
        self.commands.put_nowait((kind, payload, done, answer))
        deadline = time.monotonic() + self.client.lab.args.command_timeout + 2
        while not done.wait(0.05):
            require(not self.error and self.thread.is_alive(), self.error or 'continuous flow stopped')
            require(time.monotonic() < deadline, 'continuous flow barrier deadline')
        if isinstance(answer[0], Exception): raise answer[0]
        return answer[0]

    def establish(self, tag='A'):
        return self._request('warmup', (tag,))

    def stage(self, name, expect='reply', tag='A'):
        self._request('stage', (name, expect, tag))

    def probe(self, phase, expect, tag=None):
        return self._request('probe', (phase, expect, tag))

    def finish(self):
        self.stopping.set()
        self.thread.join(timeout=self.client.lab.args.command_timeout + 2)
        if self.thread.is_alive(): self.error = 'continuous flow owner did not terminate'
        failures = [r for r in self.records if r['qualifying'] and r['probe'].get('result') != 'PASS']
        return {'result': 'FAIL' if self.error or failures or not self.records else 'PASS',
                'error': self.error, 'records': list(self.records), 'connection_establishment': self.establishment,
                'maximum_send_gap_upper_bound_seconds': max((r['send_gap_upper_bound_seconds'] for r in self.records), default=None),
                'max_gap_seconds': self.max_gap, 'interval_seconds': self.interval,
                'lifetime_seconds': self.lifetime, 'record_limit': self.limit,
                'state_invalidation_verified': False,
                'limitation': 'No typed PF state identity/expiry evidence; activity does not prove state invalidation'}


class Lab:
    def __init__(self, args, fixture):
        self.args, self.fixture = args, fixture
        self.work = args.work
        self.service_type = getattr(args, 'service_type', 'ClusterIP')
        require(self.service_type in ('ClusterIP', 'NodePort'), 'unsupported Service mode')
        self.udp_port = self.tcp_port = fixture['port']
        self.run_id = uuid.uuid4().hex
        self.name = 'udp-q-' + self.run_id[:16]
        self.clients, self.objects, self.pods = [], [], {}
        self.probe_source = Path(__file__).with_name('udp-workload-probe.go').read_text()
        self.kubectl = ['sudo', '-n', 'kubectl', '--kubeconfig=' + args.kubeconfig,
                        '--request-timeout=30s', '-n', fixture['namespace']]
        self.report = {'retained_state_result': 'NOT_VERIFIED', 'state_invalidation_verified': False, 'result': 'RUNNING', 'run_id': self.run_id, 'objects': self.objects,
                       'probes': [], 'controls': [], 'cleanup': [], 'phases': [],
                       'fixture': fixture, 'time_budgets': {'probe_seconds': args.probe_timeout,
                       'command_seconds': args.command_timeout, 'converge_seconds': args.converge_timeout,
                       'remote_client_lifetime_seconds': 1800},
                       'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 'scope': 'IPv4 ' + self.service_type + ' UDP from a local Pod; external reachability not tested',
                       'probe_sha256': hashlib.sha256(self.probe_source.encode()).hexdigest()}

    def save(self):
        (self.work / 'result.json').write_text(json.dumps(self.report, indent=2) + '\n')

    def evidence(self, label, value):
        path = self.work / (label + '.txt')
        with path.open('a') as stream:
            stream.write(value + '\n')

    def ssh(self, target, argv):
        directory, port, user, key = ((self.args.control_plane, self.args.cp_port, 'tester', self.args.control_plane / 'id_ed25519')
                                     if target == 'cp' else (self.args.worker, self.args.worker_port, 'root', self.args.worker_key))
        return ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes',
                '-o', 'StrictHostKeyChecking=yes', '-o', 'UserKnownHostsFile=' + str(directory / 'known_hosts'),
                '-o', 'ConnectTimeout=60', '-o', 'ServerAliveInterval=15', '-o', 'ServerAliveCountMax=4',
                '-i', str(key), '-p', str(port), user + '@127.0.0.1', shlex.join(argv)]

    def command(self, target, argv, data=None, label='command'):
        try:
            result = subprocess.run(self.ssh(target, argv), input=data, capture_output=True,
                                    text=True, timeout=self.args.command_timeout)
        except subprocess.TimeoutExpired as error:
            def decoded(value): return value.decode(errors='replace') if isinstance(value, bytes) else value or ''
            self.evidence(label, decoded(error.stdout) + decoded(error.stderr))
            raise RuntimeError(label + ' deadline; inspect retained evidence') from error
        self.evidence(label, result.stdout + result.stderr)
        require(result.returncode == 0, label + ' failed; inspect retained evidence')
        return result.stdout

    def api(self, argv, data=None, label='api'):
        value = self.command('cp', self.kubectl + argv, json.dumps(data) if data is not None else None, label)
        return json.loads(value) if value.strip() else None

    def get(self, resource, name):
        return self.api(['get', resource, name, '-o', 'json', '--ignore-not-found=true'])

    def preflight(self):
        require(getattr(self.args,'state_collector',None), 'typed collector required for proxy9 retained-state qualification')
        self.command('cp', ['test', '-f', '/etc/5bsd-cloud-disposable'])
        self.command('worker', ['test', '-f', '/tests/5bsd-cloud-disposable'])
        digest = self.command('worker', ['sha256', '-q', '/usr/local/bin/kube-proxy']).strip()
        require(digest == self.fixture['worker']['proxy_sha256'], 'proxy binary mismatch')
        require(self.command('worker', ['sysctl', '-n', 'net.pf.filter_local']).strip() == '1', 'local PF filtering disabled')
        require('Status: Enabled' in self.command('worker', ['pfctl', '-si']), 'PF disabled')
        node = self.get('node', self.fixture['worker']['name'])
        require(node and node['metadata']['uid'] == self.fixture['worker']['uid'], 'worker node UID mismatch')
        require(node['status']['nodeInfo']['operatingSystem'] == 'freebsd', '5BSD/FreeBSD worker required')
        require(any(c['type'] == 'Ready' and c['status'] == 'True' for c in node['status']['conditions']), 'worker not Ready')
        self.check_pods()
        identity = self.command('cp', self.kubectl + ['exec', self.fixture['client']['name'], '--', self.fixture['client']['executable'], 'identity'], label='client-binary-identity').strip()
        require(identity == self.fixture['client']['binary_sha256'], 'client fixture binary mismatch')
        self.report['client_binary_sha256'] = identity
        require(self.pods['client']['spec']['nodeName'] == self.fixture['worker']['name'], 'client must traverse target PF worker')
        require(self.pods['backend_a']['status']['podIP'] != self.pods['backend_b']['status']['podIP'], 'distinct backend addresses required')
        if self.service_type == 'NodePort':
            address = getattr(self.args, 'node_ip', None)
            require(address, 'NodePort requires explicit --node-ip')
            address = str(ipaddress.IPv4Address(address))
            require(not any((ipaddress.IPv4Address(address).is_loopback, ipaddress.IPv4Address(address).is_unspecified, ipaddress.IPv4Address(address).is_multicast, address == '255.255.255.255')), 'unicast worker IPv4 required')
            require(address in [a['address'] for a in node['status'].get('addresses', []) if a['type'] in ('InternalIP', 'ExternalIP')], 'node IP not registered on identified worker')
            interfaces = self.command('worker', ['ifconfig', '-a'], label='node-interfaces')
            require(address in re.findall(r'^\s*inet\s+(\d+\.\d+\.\d+\.\d+)\s', interfaces, re.M), 'node IP absent from worker interfaces')
            require(address not in [p['status']['podIP'] for p in self.pods.values()], 'node IP overlaps fixture Pod')
            self.node_ip = address
        self.report['traffic'] = {'origin': 'local-worker-pod', 'source_ip': self.pods['client']['status']['podIP'],
                                  'external_reachability_tested': False, 'external_traffic_policy': 'Cluster' if self.service_type == 'NodePort' else None,
                                  'pf_source_selector': 'any'}
        self.report['node'] = node; self.save()

    def check_pods(self):
        for role in ('client', 'backend_a', 'backend_b'):
            pod = self.get('pod', self.fixture[role]['name'])
            require(pod and pod['metadata']['uid'] == self.fixture[role]['uid'], role + ' Pod UID mismatch')
            require(not pod['metadata'].get('deletionTimestamp') and pod['status']['phase'] == 'Running', role + ' Pod not running')
            require(not pod['spec'].get('hostNetwork', False), 'Pod network fixture required')
            require(any(c['type'] == 'Ready' and c['status'] == 'True' for c in pod['status'].get('conditions', [])), role + ' Pod not Ready')
            address = str(ipaddress.IPv4Address(pod['status']['podIP']))
            if role in self.pods:
                require(address == self.pods[role]['status']['podIP'], 'fixture IP changed')
            if role == 'client': require(pod['spec']['nodeName'] == self.fixture['worker']['name'], 'client moved from target worker')
            self.pods[role] = pod
        self.report['pods'] = self.pods; self.save()

    def create(self, resource, obj):
        obj['metadata'].update(namespace=self.fixture['namespace'])
        obj['metadata'].setdefault('labels', {})[RUN_LABEL] = self.run_id
        record = {'resource': resource, 'name': obj['metadata']['name'], 'uid': None, 'intent': obj}
        self.objects.append(record); self.save()
        created = self.api(['create', '-f', '-', '-o', 'json'], obj, 'create-' + resource)
        require(created['metadata']['labels'].get(RUN_LABEL) == self.run_id, 'create label mismatch')
        record['uid'] = created['metadata']['uid']; record['created'] = created; self.save()
        return record

    def provision(self):
        port = self.fixture['port']
        service = {'apiVersion': 'v1', 'kind': 'Service', 'metadata': {'name': self.name},
                   'spec': {'type': self.service_type, 'ports': [
                       {'name': 'udp', 'protocol': 'UDP', 'port': port, 'targetPort': port},
                       {'name': 'tcp', 'protocol': 'TCP', 'port': port, 'targetPort': port}]}}
        if self.service_type == 'NodePort': service['spec']['externalTrafficPolicy'] = 'Cluster'
        self.service = self.create('service', service)
        self.configure_frontends(self.service['created'])
        for protocol in ('udp', 'tcp'):
            obj = {'apiVersion': 'discovery.k8s.io/v1', 'kind': 'EndpointSlice',
                   'metadata': {'name': self.name + '-' + protocol, 'labels': {
                       'kubernetes.io/service-name': self.name, 'endpointslice.kubernetes.io/managed-by': '5bsd-udp-lab'}},
                   'addressType': 'IPv4', 'ports': [{'name': protocol, 'protocol': protocol.upper(), 'port': port}],
                   'endpoints': [self.backend('backend_a')]}
            record = self.create('endpointslice', obj)
            if protocol == 'udp': self.udp = record

    def configure_frontends(self, service):
        spec = service['spec']
        require(spec['type'] == self.service_type, 'Service type changed')
        self.cluster_ip = str(ipaddress.IPv4Address(spec['clusterIP']))
        ports = {p['protocol']: p for p in spec['ports']}
        require(len(spec['ports']) == 2 and set(ports) == {'TCP', 'UDP'}, 'both protocol frontends required')
        for protocol, port in ports.items():
            require(port['name'] == protocol.lower() and port['port'] == self.fixture['port'] and port['targetPort'] == self.fixture['port'], 'Service port changed')
        if self.service_type == 'NodePort':
            require(spec.get('externalTrafficPolicy') == 'Cluster', 'Local NodePort source-class policy is not qualified')
            for port in ports.values():
                require(type(port.get('nodePort')) is int and 1 <= port['nodePort'] <= 65535, 'allocated nodePort missing or invalid')
            require(self.cluster_ip != self.node_ip, 'ClusterIP overlaps selected node IP')
            self.destination = self.node_ip
            self.udp_port, self.tcp_port = ports['UDP']['nodePort'], ports['TCP']['nodePort']
        else:
            self.destination = self.cluster_ip
        self.frontend_spec = {key: spec.get(key) for key in ('type', 'clusterIP', 'ports', 'externalTrafficPolicy', 'internalTrafficPolicy')}
        self.report['frontends'] = {'address': self.destination, 'udp_port': self.udp_port, 'tcp_port': self.tcp_port,
                                    'cluster_ip': self.cluster_ip, 'cluster_port': self.fixture['port'],
                                    'nodeport_ports_same_number': self.service_type == 'NodePort' and self.udp_port == self.tcp_port}
        self.save()

    def backend(self, role):
        pod = self.pods[role]
        return {'addresses': [pod['status']['podIP']], 'nodeName': pod['spec']['nodeName'],
                'conditions': {'ready': True}, 'targetRef': {'apiVersion': 'v1', 'kind': 'Pod',
                'namespace': self.fixture['namespace'], 'name': pod['metadata']['name'], 'uid': pod['metadata']['uid']}}

    def set_endpoint(self, role):
        current = self.get('endpointslice', self.udp['name'])
        require(current and current['metadata']['uid'] == self.udp['uid'], 'UDP EndpointSlice UID changed')
        require(current['metadata']['labels'].get(RUN_LABEL) == self.run_id, 'UDP EndpointSlice ownership changed')
        patch = [{'op': 'test', 'path': '/metadata/uid', 'value': self.udp['uid']},
                 {'op': 'test', 'path': '/metadata/resourceVersion', 'value': current['metadata']['resourceVersion']},
                 {'op': 'replace', 'path': '/endpoints', 'value': [] if role is None else [self.backend(role)]}]
        self.api(['patch', 'endpointslice', self.udp['name'], '--type=json', '-p', json.dumps(patch), '-o', 'json'])

    def rules(self, label):
        return self.command('worker', ['pfctl', '-a', 'cni-rdr/*', '-vvsr'], label=label)

    def converge(self, role):
        deadline = time.monotonic() + self.args.converge_timeout
        while True:
            rules = self.rules('converge-' + (role or 'empty'))
            if role is None:
                try: drop_packets(rules, self.destination, self.udp_port); return
                except RuntimeError: pass
            elif endpoint_rules(rules, self.destination, self.udp_port, self.pods[role]['status']['podIP'], self.fixture['port']):
                return
            require(time.monotonic() < deadline, 'PF rules failed to converge')
            time.sleep(2)

    def new_client(self, destination, source_port):
        return Client(self, destination, self.udp_port if destination == self.destination else self.fixture['port'], source_port)

    def fresh(self, phase, destination, source_port, expect, tag=None):
        client = self.new_client(destination, source_port)
        try: return client.probe(phase, expect, tag)
        finally:
            client.close(); self.clients.remove(client)

    def tcp(self, phase, destination):
        token = uuid.uuid4().hex
        result = self.command('cp', self.kubectl + ['exec', self.fixture['client']['name'], '--',
                              self.fixture['client']['executable'], 'tcp-client',
                              '--destination', destination, '--port', str(self.tcp_port if destination == getattr(self, 'destination', None) else self.fixture['port']),
                              '--timeout', str(self.args.probe_timeout), '--token', token, '--tag', 'A',
                              '--lifetime', '1800'], label='tcp-' + phase)
        require(result.strip() == token, 'TCP echo mismatch')
        self.report['controls'].append({'phase': phase, 'kind': 'tcp', 'destination': destination, 'port': self.tcp_port if destination == getattr(self, 'destination', None) else self.fixture['port'], 'token': token, 'result': 'PASS'}); self.save()

    def controls(self, phase, port_base):
        self.check_pods()
        for record in self.objects:
            current = self.get(record['resource'], record['name'])
            require(current and current['metadata']['uid'] == record['uid'] and current['metadata'].get('labels', {}).get(RUN_LABEL) == self.run_id, 'qualification resource ownership changed')
            if record['resource'] == 'service':
                require({key: current['spec'].get(key) for key in self.frontend_spec} == self.frontend_spec, 'Service frontend/policy changed')
        for offset, role, tag in ((0, 'backend_a', 'A'), (1, 'backend_b', 'B')):
            result = self.fresh(phase + '-direct-' + tag, self.pods[role]['status']['podIP'], port_base + offset, 'reply', tag)
            require(result.get('result') == 'PASS', 'direct UDP backend health failed')
        self.tcp(phase + '-direct', self.pods['backend_a']['status']['podIP'])
        self.tcp(phase + '-service', self.destination)
        if self.service_type == 'NodePort':
            self.tcp(phase + '-same-cluster-port', self.cluster_ip)

    def retained_phase(self,label,flows,persistent_tag,fresh_expect,fresh_tag,port):
        self.controls(label+'-before',port+10)
        before=drop_packets(self.rules(label+'-before'),self.destination,self.udp_port) if fresh_expect=='timeout' and not getattr(self,'service_absent',False) else None
        results=[f.probe(label+'-persistent-'+str(i),'reply',persistent_tag) for i,f in enumerate(flows)]
        results.append(self.fresh(label+'-fresh',self.destination,port,fresh_expect,fresh_tag))
        after=drop_packets(self.rules(label+'-after'),self.destination,self.udp_port) if before is not None else None
        self.controls(label+'-after',port+12)
        passed=all(r.get('result')=='PASS' for r in results) and (before is None or after>before)
        self.report['phases'].append({'phase':label,'result':'PASS' if passed else 'FAIL',
            'persistent_expected':'reply-'+persistent_tag,'fresh_expected':fresh_expect+'-'+str(fresh_tag),
            'required_controls_passed':True,'drop_packets':[before,after],
            'per_probe_counter_attribution_verified':False,'state_invalidation_verified':False})
        self.save()

    def retained_snapshot(self,label,baseline,source_port=None,backend_role='backend_a'):
        # Retention is REQUIRED here, not the obsolete unconditional stale-state failure.
        observed=self.state_snapshot(label,source_port=source_port,backend_role=backend_role)
        require(retained_former_state(baseline,observed),'required established UDP state identity lost')
        observed['expected_retained_state']=True;self.save();return observed

    def phase(self, label, client, source_port, expect, tag, control_base):
        self.controls(label + '-before', control_base)
        before = drop_packets(self.rules(label + '-before'), self.destination, self.udp_port) if expect == 'timeout' else None
        persistent = client.probe(label + '-persistent', expect, tag)
        middle = drop_packets(self.rules(label + '-middle'), self.destination, self.udp_port) if expect == 'timeout' else None
        fresh = self.fresh(label + '-fresh', self.destination, source_port, expect, tag)
        after = drop_packets(self.rules(label + '-after'), self.destination, self.udp_port) if expect == 'timeout' else None
        self.controls(label + '-after', control_base + 2)
        passed = persistent.get('result') == 'PASS' and fresh.get('result') == 'PASS'
        if expect == 'timeout': passed = passed and middle > before and after > middle
        self.report['phases'].append({'phase': label, 'result': 'PASS' if passed else 'FAIL',
                                      'drop_packets': [before, middle, after],
                                      'drop_counter_scope': 'aggregate frontend; continuous flow may contribute',
                                      'per_probe_counter_attribution_verified': False,
                                      'required_controls_passed': True})
        self.save()
        # Preserve evidence and continue to B even when retained state makes the
        # empty phase fail. Missing controls throw instead and cannot qualify.

    def cleanup(self):
        for client in list(self.clients):
            try: client.close(); self.report['cleanup'].append({'client_source_port': client.source_port, 'closed': True})
            except Exception as error:
                self.report['cleanup'].append({'client_source_port': client.source_port, 'closed': False, 'error': str(error), 'remote_lifetime_bound_seconds': 1800})
                self.report['result'] = 'FAIL'
        for record in reversed(self.objects):
            try:
                current = self.get(record['resource'], record['name'])
                if current is None:
                    self.report['cleanup'].append({'name': record['name'], 'absent': True}); continue
                require(current['metadata'].get('labels', {}).get(RUN_LABEL) == self.run_id, 'cleanup refused foreign run label')
                uid = current['metadata']['uid']
                require(record['uid'] is None or uid == record['uid'], 'cleanup refused replacement UID')
                # A timed-out create may have succeeded. Recovery is restricted
                # to its pre-recorded unique name and unguessable run label.
                if record['uid'] is None:
                    record['uid'] = uid; record['uid_recovered_after_uncertain_create'] = True; self.save()
                group = '/api/v1' if record['resource'] == 'service' else '/apis/discovery.k8s.io/v1'
                plural = 'services' if record['resource'] == 'service' else 'endpointslices'
                uri = group + '/namespaces/' + self.fixture['namespace'] + '/' + plural + '/' + record['name']
                options = {'apiVersion': 'v1', 'kind': 'DeleteOptions', 'preconditions': {'uid': uid}}
                self.api(['delete', '--raw', uri, '-f', '-'], options, 'delete-' + record['resource'])
                deadline = time.monotonic() + self.args.converge_timeout
                while True:
                    remaining = self.get(record['resource'], record['name'])
                    if remaining is None: break
                    require(remaining['metadata']['uid'] == uid, 'replacement appeared after cleanup request')
                    require(time.monotonic() < deadline, 'owned resource deletion not observed')
                    time.sleep(2)
                self.report['cleanup'].append({'name': record['name'], 'uid': uid, 'deleted_with_uid_precondition': True})
            except Exception as error:
                self.report['cleanup'].append({'name': record['name'], 'error': str(error)})
                self.report['result'] = 'FAIL'
            self.save()

    def state_snapshot(self, label, baseline=None, source_port=None, backend_role='backend_a'):
        path = getattr(self.args, 'state_collector', None)
        if path is None: return None
        digest = self.command('worker', ['sha256', '-q', path], label='collector-hash-' + label).strip()
        require(digest == self.args.state_collector_sha256, 'state collector hash mismatch')
        raw = self.command('worker', [path], label='state-inventory-' + label)
        require(len(raw.encode()) <= 64 * 1024 * 1024, 'oversized typed inventory')
        def unique(pairs):
            value = {}
            for k, v in pairs:
                require(k not in value, 'duplicate inventory JSON key'); value[k] = v
            return value
        snapshot = correlate_states(json.loads(raw, object_pairs_hook=unique),
                    [self.pods['client']['status']['podIP'], self.fixture['source_port'] if source_port is None else source_port],
                    [self.destination, self.udp_port],
                    [self.pods[backend_role]['status']['podIP'], self.fixture['port']])
        snapshot.update(label=label, collector_path=path, collector_sha256=digest,
                        inventory_sha256=hashlib.sha256(raw.encode()).hexdigest())
        snapshot['continuity_assessment'] = 'Not established by absence, changed identity/keys or incompatible lifetime; no invalidation proof'
        snapshot['retained_former_state_after_convergence'] = bool(baseline and retained_former_state(baseline, snapshot))
        self.report.setdefault('state_snapshots', []).append(snapshot)
        if snapshot['retained_former_state_after_convergence']:
            snapshot['continuity_assessment'] = 'Former mapping retained with matching state identity, both keys and compatible creation interval'
            self.report['retained_state_result'] = 'FAIL'
        self.save()
        return snapshot

    def start_flow(self, client, tag='A'):
        flow = ContinuousFlow(client)
        try:
            flow.establish(tag)
        except Exception:
            flow.finish()
            raise
        return flow

    def run(self):
        flow = None
        self.save()
        try:
            self.preflight(); self.provision(); self.converge('backend_a')
            self.client_probe_timeout = 1.0
            client = self.new_client(self.destination, self.fixture['source_port'])
            del self.client_probe_timeout
            flow = self.start_flow(client)
            flow.stage('A', 'reply', 'A')
            require(flow.probe('A-continuity-established', 'reply', 'A').get('result') == 'PASS',
                    'first continuous A probe failed')
            base = self.fixture['source_port']
            self.phase('A', flow, base + 1, 'reply', 'A', base + 10)
            self.state_snapshot('A-established')
            flow.stage('transition')
            baseline = self.state_snapshot('before-empty')
            self.set_endpoint(None); self.converge(None)
            self.retained_snapshot('empty-converged', baseline)
            flow.stage('empty', 'reply', 'A')
            self.retained_phase('empty', [flow], 'A', 'timeout', None, base + 2)
            flow.stage('transition')
            self.state_snapshot('before-B')
            self.set_endpoint('backend_b'); self.converge('backend_b')
            self.state_snapshot('B-converged', baseline)
            flow.stage('B', 'reply', 'B')
            self.phase('B', flow, base + 3, 'reply', 'B', base + 30)
            self.state_snapshot('B-after', baseline)
            self.report['result'] = 'PASS' if all(p['result'] == 'PASS' for p in self.report['phases']) else 'FAIL'
        except Exception as error:
            self.report.update(result='FAIL', error=str(error))
        finally:
            if flow is not None:
                self.report['continuous_flow'] = flow.finish()
                if self.report['continuous_flow']['result'] != 'PASS': self.report['result'] = 'FAIL'
            self.report['traffic_result'] = self.report['result']
            if self.report.get('retained_state_result') == 'FAIL': self.report['result'] = 'FAIL'
            self.cleanup(); self.save()
        return self.report


def validate_fixture(fixture):
    name = re.compile(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?')
    require(isinstance(fixture, dict), 'fixture object required')
    require(name.fullmatch(fixture['namespace']) is not None, 'invalid namespace')
    for role in ('client', 'backend_a', 'backend_b', 'worker'):
        require(name.fullmatch(fixture[role]['name']) is not None and bool(fixture[role]['uid']), 'fixture name/UID required')
    require(len({fixture[r]['name'] for r in ('client', 'backend_a', 'backend_b')}) == 3, 'three distinct fixture Pods required')
    require(re.fullmatch('[0-9a-f]{64}', fixture['worker']['proxy_sha256']) is not None, 'proxy SHA256 required')
    require(type(fixture['port']) is int and 1024 <= fixture['port'] <= 65535, 'unprivileged fixture port required')
    require(type(fixture['source_port']) is int and 1024 <= fixture['source_port'] <= 65000, 'source-port range required')
    require(re.fullmatch('[0-9a-f]{64}', fixture['client']['binary_sha256']) is not None, 'client binary SHA256 required')
    require(fixture['client']['executable'].startswith('/') and '\n' not in fixture['client']['executable'], 'absolute fixture executable path required')


def main(lab_class=Lab):
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('work', 'control-plane', 'worker', 'worker-key', 'fixture'):
        parser.add_argument('--' + field, type=Path, required=True)
    for field in ('cp-port', 'worker-port'):
        parser.add_argument('--' + field, type=int, required=True)
    parser.add_argument('--kubeconfig', required=True, help='existing path on control-plane VM; never exported')
    parser.add_argument('--service-type', choices=('ClusterIP', 'NodePort'), default='ClusterIP')
    parser.add_argument('--node-ip', help='explicit registered worker IPv4 for local-Pod NodePort mode')
    parser.add_argument('--state-collector', required=True, help='explicit existing private worker collector executable; read only')
    parser.add_argument('--state-collector-sha256', required=True, help='verified collector binary digest')
    parser.add_argument('--probe-timeout', type=float, default=10)
    parser.add_argument('--command-timeout', type=float, default=180)
    parser.add_argument('--converge-timeout', type=float, default=180)
    args = parser.parse_args()
    require(not args.work.exists() and all(p.resolve().is_relative_to('/usr/obj') for p in
            (args.work, args.control_plane, args.worker, args.worker_key, args.fixture)), 'new work and lab inputs under /usr/obj required')
    require(all(1024 <= p <= 65535 for p in (args.cp_port, args.worker_port)), 'invalid lab SSH ports')
    require(args.kubeconfig.startswith('/') and '\n' not in args.kubeconfig, 'absolute control-plane kubeconfig path required')
    require(0 < args.probe_timeout <= 60 and args.probe_timeout < args.command_timeout <= 300 and 0 < args.converge_timeout <= 300, 'invalid time budgets')
    require((args.service_type == 'NodePort') == bool(args.node_ip), '--node-ip required only for NodePort mode')
    require(bool(args.state_collector) == bool(args.state_collector_sha256), 'collector path and SHA must be supplied together')
    if args.state_collector:
        require(args.state_collector.startswith('/tmp/5bsd-pf-state-') and '..' not in args.state_collector.split('/')
                and re.fullmatch(r'/[A-Za-z0-9_./-]+', args.state_collector) is not None, 'private collector path required')
        require(re.fullmatch('[0-9a-f]{64}', args.state_collector_sha256) is not None, 'collector SHA256 required')
    fixture = json.loads(args.fixture.read_text()); validate_fixture(fixture)
    os.umask(0o077); args.work.mkdir(mode=0o700)
    (args.work / 'runner.py').write_bytes(Path(__file__).read_bytes())
    def interrupted(signum, frame):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise InterruptedError('qualification interrupted by signal ' + str(signum))
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    report = lab_class(args, fixture).run()
    print(json.dumps({'result': report['result'], 'evidence': str(args.work)}))
    return int(report['result'] != 'PASS')


if __name__ == '__main__':
    raise SystemExit(main())
