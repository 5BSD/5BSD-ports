#!/usr/bin/env python3.12
"""Read-only offline evidence checks; never collects guest data or certifies a live run."""
import argparse
import hashlib
import json
from pathlib import Path


def require(ok, message):
    if not ok:
        raise ValueError(message)


def integer(n, label, upper=4095):
    require(type(n) is int and 0 <= n <= upper, 'invalid '+label)
    return n


def mapping(nodes):
    """Canonical physical tuples, with independent duplicate/completeness checks."""
    require(isinstance(nodes, list) and nodes, 'nonempty topology required; counts are insufficient')
    domains, groups, threads, rows = set(), set(), set(), []
    for node in nodes:
        domain = integer(node['node_id'], 'domain', 255)
        require(domain not in domains, 'duplicate domain')
        domains.add(domain)
        require(not node.get('memory') and not node.get('distances') and not node.get('caches') and not node.get('hugepages'), 'unmeasured domain data published')
        for core in node.get('cores') or []:
            socket, cid = integer(core['socket_id'], 'socket'), integer(core['core_id'], 'core')
            require((socket, cid) not in groups, 'physical core duplicated or crosses domains')
            groups.add((socket, cid))
            require(not core.get('caches') and not core.get('uncore_caches'), 'unmeasured cache data published')
            ids = core['thread_ids']
            require(isinstance(ids, list) and ids, 'empty physical core')
            for tid in ids:
                integer(tid, 'logical CPU')
                require(tid not in threads, 'logical CPU duplicated')
                threads.add(tid)
                rows.append((tid, domain, socket, cid))
    require(threads, 'topology has no CPUs')
    return sorted(domains), sorted(rows), len(groups), len({r[2] for r in rows})


def topology(info, oracle):
    expected = mapping(oracle['topology'])
    observed = mapping(info['topology'])
    online = oracle['online']
    require(isinstance(online, list) and online, 'explicit online CPU oracle required')
    for cpu in online:
        integer(cpu, 'oracle CPU')
    require(len(set(online)) == len(online), 'duplicate oracle online CPU')
    require(sorted(online) == [r[0] for r in expected[1]], 'oracle topology does not cover online CPUs')
    require(observed == expected, 'physical mapping differs from independent oracle')
    counts = {'num_cores': len(online), 'num_physical_cores': expected[2], 'num_sockets': expected[3]}
    for key, value in counts.items():
        require(type(info[key]) is int and info[key] == value, 'incorrect '+key)
    return {'scope': 'exact supplied MachineInfo mapping versus supplied oracle', 'counts': counts,
            'cpu_domain_socket_core': observed[1], 'domain_ids': observed[0]}


def unavailable(info, capacity, physical):
    integer(capacity, 'capacity')
    require(capacity > 0, 'positive capacity required')
    require(not info.get('topology'), 'unavailable topology must not fabricate mapping')
    require(type(info['num_sockets']) is int and info['num_sockets'] == 0, 'unavailable topology must not fabricate sockets')
    integer(physical, 'kernel physical core count')
    require(0 < physical <= capacity, 'invalid kernel physical core count')
    for key, expected in (('num_cores', capacity), ('num_physical_cores', physical)):
        require(type(info[key]) is int and info[key] == expected, 'fallback capacity changed: '+key)
    return {'scope': 'unavailable optional topology preserves capacity; no physical mapping established'}


DEFAULTS = {'cpuManagerPolicy': ('', 'none'), 'memoryManagerPolicy': ('', 'None'),
            'topologyManagerPolicy': ('', 'none'), 'topologyManagerScope': ('', 'container')}
EMPTY = ('cpuManagerPolicyOptions', 'topologyManagerPolicyOptions', 'reservedMemory', 'reservedSystemCPUs')


def default_none(document):
    c = document['kubeletconfig']
    for field, accepted in DEFAULTS.items():
        require(c.get(field, '') in accepted, 'unsupported '+field)
    for field in EMPTY:
        if field not in c:
            continue
        value = c[field]
        kind = str if field == 'reservedSystemCPUs' else (list if field == 'reservedMemory' else dict)
        require(type(value) is kind or (value is None and kind is not str), 'malformed '+field)
        require(not value, 'unsupported '+field)
    return c


# Deliberately supported test cases, not a general Kubernetes config validator.
CASES = {
 'cpu-static': ('cpuManagerPolicy', 'static', 'FreeBSD CPU manager policy "static" is unavailable: allocation/reconciliation and hard resource enforcement are not implemented; use none'),
 'cpu-options': ('cpuManagerPolicyOptions', {'full-pcpus-only':'true'}, 'FreeBSD CPU manager policy options are unavailable'),
 'topology-policy': ('topologyManagerPolicy', 'single-numa-node', 'FreeBSD topology manager policy "single-numa-node" is unavailable; use none'),
 'topology-scope': ('topologyManagerScope', 'pod', 'FreeBSD topology manager scope "pod" is unavailable; use container'),
 'topology-options': ('topologyManagerPolicyOptions', {'prefer-closest-numa-nodes':'true'}, 'FreeBSD topology manager policy options are unavailable'),
 'memory-static': ('memoryManagerPolicy', 'Static', 'FreeBSD memory manager policy "Static" is unavailable; use None'),
 'memory-reservation': ('reservedMemory', [{'numaNode':0,'limits':{'memory':'128Mi'}}], 'FreeBSD memory manager reservations are unavailable'),
 'reserved-cpus': ('reservedSystemCPUs', '0', 'FreeBSD reservedSystemCPUs is unavailable: the current CPU manager does not exclude reserved CPUs from workloads'),
}


def refusal(baseline, attempted, case, exit_code, log):
    before = default_none(baseline)
    field, value, diagnostic = CASES[case]
    expected = dict(before, **{field:value})
    require(attempted['kubeletconfig'] == expected, 'probe must change exactly the selected field from valid baseline')
    require(type(exit_code) is int and 0 < exit_code < 124, 'ordinary nonzero process exit required; timeout/signal is not refusal')
    # JSON log messages escape quotes, while plain klog may emit literal quotes.
    escaped = json.dumps(diagnostic)[1:-1]
    require(diagnostic in log or escaped in log, 'exact FreeBSD policy refusal absent; earlier generic failure is not evidence')
    return {'scope': 'supplied config delta, nonzero exit, and exact diagnostic only',
            'case':case, 'residual_process_absence_verified':False, 'baseline_startup_verified':False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='mode',required=True)
    q=sub.add_parser('mapping');q.add_argument('--machine',type=Path,required=True);q.add_argument('--oracle',type=Path,required=True)
    q=sub.add_parser('unavailable');q.add_argument('--machine',type=Path,required=True);q.add_argument('--capacity',type=int,required=True);q.add_argument('--physical-cores',type=int,required=True)
    q=sub.add_parser('default-none');q.add_argument('--config',type=Path,required=True)
    q=sub.add_parser('refusal');q.add_argument('--baseline',type=Path,required=True);q.add_argument('--attempted',type=Path,required=True);q.add_argument('--case',choices=CASES,required=True);q.add_argument('--exit-code',type=int,required=True);q.add_argument('--log',type=Path,required=True)
    a=p.parse_args()
    files={key: value for key,value in vars(a).items() if isinstance(value,Path)}
    # Bound input allocation, retain identities of exactly the bytes evaluated.
    raw={}
    for key,path in files.items():
        with path.open('rb') as stream:
            data=stream.read(4*1024*1024+1)
        require(len(data)<=4*1024*1024,'oversize evidence: '+key)
        raw[key]=data
    def load(key):return json.loads(raw[key])
    if a.mode=='mapping':result=topology(load('machine'),load('oracle'))
    elif a.mode=='unavailable':result=unavailable(load('machine'),a.capacity,a.physical_cores)
    elif a.mode=='default-none':
        default_none(load('config'));result={'scope':'supplied config accepts default policies; startup/Ready not established'}
    else:result=refusal(load('baseline'),load('attempted'),a.case,a.exit_code,raw['log'].decode())
    result.update(result='OFFLINE_EVIDENCE_CONSISTENT',live_run_verified=False,
                  input_sha256={key:hashlib.sha256(data).hexdigest() for key,data in raw.items()})
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
