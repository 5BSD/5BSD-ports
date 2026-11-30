#!/usr/bin/env python3.12
"""Validate collected PF guest results; not cluster conformance or verified boot."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

EXPECTED={('local_delivery_test',x) for x in ('ipv4','ipv6')} | {
    ('vnet_test',x) for x in ('isolation','limits','clones','teardown_live_states','nested')}

def validate(evidence, kernel, local_test, vnet_test):
    for name,expected in [('kernel',kernel),('local-test',local_test),('vnet-test',vnet_test)]:
        if not re.fullmatch('[0-9a-f]{64}',expected):raise ValueError('invalid expected hash: '+name)
        if (evidence/(name+'.sha256')).read_text().strip()!=expected:raise ValueError('identity mismatch: '+name)
    for name in ('test-exit-status','runner-exit-status'):
        if (evidence/name).read_text().strip()!='0':raise ValueError('nonzero status: '+name)
    for name in ('rules','states','anchors','jails','interfaces'):
        if (evidence/(name+'.before')).read_bytes()!=(evidence/(name+'.after')).read_bytes():
            raise ValueError('cleanup mismatch: '+name)
    root=ET.parse(evidence/'results.xml').getroot()
    if root.tag!='testsuite':raise ValueError('unexpected JUnit root')
    seen=set()
    for case in root.findall('testcase'):
        key=(case.get('classname'),case.get('name'))
        if key not in EXPECTED or key in seen:raise ValueError('unexpected/duplicate case: '+repr(key))
        seen.add(key)
        if any(child.tag not in ('system-out','system-err') for child in case):
            raise ValueError('nonpassing case: '+repr(key))
        # Kyua encodes expected failures as stderr text, with no failure node.
        if 'Expected failure result details' in ''.join(case.itertext()):
            raise ValueError('expected failure is not a pass: '+repr(key))
    if seen!=EXPECTED:raise ValueError('missing cases: '+repr(sorted(EXPECTED-seen)))
    return {'result':'PASS','scope':'Seven specified guest PF cases and recorded cleanup/identity checks only; not Kubernetes conformance or verified boot',
            'cases':[p+':'+n for p,n in sorted(seen)],'kernel_sha256':kernel,
            'local_test_sha256':local_test,'vnet_test_sha256':vnet_test,
            'junit_sha256':hashlib.sha256((evidence/'results.xml').read_bytes()).hexdigest()}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--evidence',type=Path,required=True)
    for name in ('kernel','local-test','vnet-test'):p.add_argument('--'+name+'-sha256',required=True)
    a=p.parse_args()
    try:r=validate(a.evidence,a.kernel_sha256,a.local_test_sha256,a.vnet_test_sha256)
    except (ValueError,OSError,ET.ParseError) as error:r={'result':'FAIL','error':str(error)}
    print(json.dumps(r,indent=2));return int(r['result']!='PASS')
if __name__=='__main__':raise SystemExit(main())
