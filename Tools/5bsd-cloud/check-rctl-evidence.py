#!/usr/bin/env python3.12
"""Check the bounded jail mechanism comparison; not Kubernetes/OCI qualification."""
import argparse
import json
import re
import tarfile
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--archive', type=Path, required=True)
p.add_argument('--log', type=Path, required=True)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
if a.output.exists():
    p.error('use a new output path')
record = {'scope': 'single-process jail RSS signal enforcement, native and Linux ABI; no OCI/Kubernetes/OOM-attribution claim', 'cases': []}
try:
    log = a.log.read_text()
    if 'RCTL_PROBE_COMPLETE' not in log:
        raise RuntimeError('missing successful rule/jail cleanup marker')
    with tarfile.open(a.archive) as archive:
        def read(name):
            members = [m for m in archive.getmembers() if m.name.removeprefix('./') == name]
            if len(members) != 1 or not members[0].isfile() or members[0].size > 16384:
                raise RuntimeError('invalid evidence member: ' + name)
            return archive.extractfile(members[0]).read().decode()
        for abi in ['freebsd', 'linux']:
            for case in ['unlimited', 'control', 'over']:
                stem = abi + '-' + case
                rc = int(read(stem + '.exit'))
                rules = read(stem + '.rules').strip()
                expected = 137 if case == 'over' else 0
                amount = 16777216 if case == 'control' else 134217728
                stdout = read(stem + '.stdout').strip()
                payload = json.loads(stdout) if stdout else None
                valid = rc == expected and not read(stem + '.after-rules').strip()
                # The signal may arrive while touching pages, before JSON is written.
                if payload is None:
                    valid = valid and case == 'over'
                else:
                    valid = (valid and payload['os'] == abi and payload['uid'] == 65534
                             and payload['allocated_bytes'] == amount and payload['heap_alloc_bytes'] >= amount)
                if case == 'unlimited':
                    valid = valid and not rules
                else:
                    valid = valid and bool(re.fullmatch(r'jail:cloud-rctl-probe-[0-9]+:memoryuse:sigkill=67108864(?:/jail)?', rules))
                record['cases'].append({'abi': abi, 'case': case, 'exit': rc, 'payload': payload,
                                        'rules': rules, 'stderr': read(stem + '.stderr'),
                                        'result': 'PASS' if valid else 'FAIL'})
    record['result'] = 'PASS' if all(c['result'] == 'PASS' for c in record['cases']) else 'FAIL'
except Exception as e:
    record.update(result='FAIL', error=str(e))
a.output.write_text(json.dumps(record, indent=2) + '\n')
print(json.dumps(record, indent=2))
raise SystemExit(record['result'] != 'PASS')
