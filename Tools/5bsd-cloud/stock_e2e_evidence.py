"""Readiness and pod lifecycle evidence; never substitutes for test results."""
import time


def observe_pod(previous, pod):
    meta = pod['metadata']
    spec = pod.get('spec', {})
    status = pod.get('status', {})
    containers = status.get('containerStatuses', [])
    names = {c['name'] for c in spec.get('containers', [])}
    ids = {name: list(values) for name, values in previous.get('container_ids_seen', {}).items()}
    for container in containers:
        cid = container.get('containerID')
        if cid and cid not in ids.setdefault(container['name'], []):
            ids[container['name']].append(cid)
    complete = bool(names) and {c['name'] for c in containers} == names and len(containers) == len(names)
    ready = (complete and status.get('phase') == 'Running' and
             all(c.get('ready') and c.get('imageID') and c.get('containerID') and
                 'running' in c.get('state', {}) for c in containers))
    ready_nodes = set(previous.get('ready_nodes', []))
    if ready:
        ready_nodes.add(spec.get('nodeName'))
    return {
        'namespace': meta['namespace'], 'name': meta['name'],
        'node': spec.get('nodeName'), 'phase': status.get('phase'),
        'images': [c.get('imageID') for c in containers],
        'container_names': sorted(names), 'status_complete': complete,
        'container_ids_seen': ids, 'ready_nodes': sorted(n for n in ready_nodes if n),
        'max_restart_count': max([previous.get('max_restart_count', 0)] +
                                 [c.get('restartCount', 0) for c in containers]),
    }


def validate_pods(observed, node, counts, lifecycle='succeeded'):
    if lifecycle not in ('succeeded', 'continuous'):
        raise ValueError('unknown pod lifecycle')
    if len(observed) != sum(counts.values()):
        raise ValueError('unexpected number of test pods')
    for prefix, count in counts.items():
        if sum(p['namespace'].startswith(prefix) for p in observed.values()) != count:
            raise ValueError('missing workload coverage for ' + prefix)
    for pod in observed.values():
        if (pod['node'] != node or not pod['status_complete'] or
                not pod['images'] or not all(pod['images'])):
            raise ValueError('missing worker placement or image identity')
        if lifecycle == 'succeeded':
            if pod['phase'] != 'Succeeded':
                raise ValueError('test pod did not succeed')
        elif (pod['ready_nodes'] != [node] or pod['max_restart_count'] != 0 or
              set(pod['container_ids_seen']) != set(pod['container_names']) or
              any(len(ids) != 1 for ids in pod['container_ids_seen'].values())):
            raise ValueError('missing continuous running-container evidence')


def wait_for_readyz(probe, timeout=180, interval=5, clock=time.monotonic, sleep=time.sleep):
    """Require two consecutive healthy observations before any cluster mutation.

    probe receives its remaining per-call budget and records its own evidence.
    A false response resets the streak. Unexpected exceptions propagate.
    """
    if timeout <= 0 or interval <= 0:
        raise ValueError('positive readiness budgets required')
    deadline = clock() + timeout
    consecutive = 0
    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError('control-plane readiness did not stabilize before deadline')
        healthy = probe(min(45, remaining))
        consecutive = consecutive + 1 if healthy else 0
        if clock() >= deadline:
            raise TimeoutError('control-plane readiness observation exceeded deadline')
        if consecutive == 2:
            return
        sleep(min(interval, deadline - clock()))
