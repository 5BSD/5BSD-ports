"""Pod lifecycle evidence for stock E2E runs; never substitutes for test results."""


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
