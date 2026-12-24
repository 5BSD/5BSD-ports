"""Exact single-container restart identity for the emptyDir lab qualification."""
import re
CID = re.compile(r'cri-o://[0-9a-f]{64}\Z')
class EvidenceError(ValueError): pass

def identity(pod):
    meta, spec, status = pod.get('metadata', {}), pod.get('spec', {}), pod.get('status', {})
    containers, states = spec.get('containers', []), status.get('containerStatuses', [])
    if len(containers) != 1 or len(states) != 1:
        raise EvidenceError('exactly one declared and observed container required')
    cs = states[0]
    result = dict(podUID=meta.get('uid'), node=spec.get('nodeName'),
                  containerName=containers[0].get('name'), containerID=cs.get('containerID'),
                  restartCount=cs.get('restartCount'))
    if any(not isinstance(result[k], str) or not result[k] for k in ['podUID','node','containerName']):
        raise EvidenceError('missing pod/node/container identity')
    if cs.get('name') != result['containerName'] or not isinstance(result['containerID'], str) or not CID.fullmatch(result['containerID']):
        raise EvidenceError('invalid or mismatched container identity')
    if type(result['restartCount']) is not int or result['restartCount'] < 0:
        raise EvidenceError('invalid restart count')
    return result

def is_ready(pod):
    status = pod.get('status', {})
    states = status.get('containerStatuses', [])
    return (len(states) == 1 and states[0].get('ready') is True and
            isinstance(states[0].get('state', {}).get('running'), dict) and
            any(x.get('type') == 'Ready' and x.get('status') == 'True'
                for x in status.get('conditions', [])))

def check_restart(pod, old):
    """Return False while same instance remains; reject unrelated replacements."""
    # Declaration identity remains authoritative even while kubelet has no
    # runtime status to report. Do not turn a replacement Pod into a timeout.
    meta, spec = pod.get('metadata', {}), pod.get('spec', {})
    containers = spec.get('containers', [])
    if not isinstance(containers, list) or len(containers) != 1:
        raise EvidenceError('exactly one declared container required')
    declared = dict(podUID=meta.get('uid'), node=spec.get('nodeName'),
                    containerName=containers[0].get('name'))
    for key in ['podUID','node','containerName']:
        if not declared[key] or declared[key] != old[key]:
            raise EvidenceError('restart changed '+key)
    states = pod.get('status', {}).get('containerStatuses')
    if states is None or states == []:
        return False
    if not isinstance(states, list) or len(states) != 1:
        raise EvidenceError('ambiguous observed container status')
    cs = states[0]
    if cs.get('name') != old['containerName']:
        raise EvidenceError('observed container name changed')
    cid = cs.get('containerID')
    if cid is None or cid == '':
        # An absent runtime ID cannot prove a restart. Reject contradictory
        # evidence already present, but allow genuinely unavailable fields.
        if 'restartCount' in cs and (type(cs['restartCount']) is not int or
                cs['restartCount'] not in (old['restartCount'], old['restartCount']+1)):
            raise EvidenceError('invalid intermediate restart count')
        # lastState can still describe the old instance's earlier predecessor.
        # Without a runtime ID there is no new instance to bind it to. Validate
        # the exact stopped predecessor once the replacement ID is available.
        return False
    current = identity(pod)
    if current['containerID'] == old['containerID']:
        if current['restartCount'] != old['restartCount']:
            raise EvidenceError('same container changed restart count')
        return False
    if current['restartCount'] != old['restartCount'] + 1:
        raise EvidenceError('not the single observed restart')
    terminal = pod['status']['containerStatuses'][0].get('lastState', {}).get('terminated', {})
    if terminal.get('containerID') != old['containerID']:
        raise EvidenceError('restart predecessor does not match stopped container')
    return is_ready(pod)

def resume_prior(previous, name, pod):
    if previous.get('evidence_format') != 2:
        raise EvidenceError('legacy resume lacks bound restart evidence')
    matches = [x for x in previous.get('cases', []) if x.get('name') == name+'-stop-intent']
    if len(matches) != 1: raise EvidenceError('resume needs exactly one durable stop intent')
    prior = matches[0]
    if not re.fullmatch(r'retained-[0-9a-f]{32}-(native|linux)', prior.get('value', '')):
        raise EvidenceError('missing unique persisted value')
    # Validate captured identity using the same strict schema.
    for key in ['podUID','node','containerName','containerID','restartCount']:
        if key not in prior: raise EvidenceError('incomplete stop intent')
    if not CID.fullmatch(prior['containerID']) or type(prior['restartCount']) is not int or prior['restartCount'] < 0:
        raise EvidenceError('invalid stop intent')
    recovered = check_restart(pod, prior)
    # Never repeat a stop after a timed-out attempt; observation may continue.
    return prior, recovered


def load_resume(path, expected_sha256):
    import hashlib, json
    with path.open('rb') as stream:
        raw = stream.read(4*1024*1024 + 1)
    if len(raw) > 4*1024*1024 or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise EvidenceError('resume size/hash mismatch')
    value = json.loads(raw)
    if not isinstance(value, dict) or value.get('evidence_format') != 2:
        raise EvidenceError('legacy resume lacks bound evidence')
    return value
