#!/usr/local/bin/python3.12
"""Verify collected CSI PV observations against exact package/test artifacts."""
import argparse
import json
from pathlib import Path

from csi_pv_evidence import load, validate, write_result

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--evidence', type=Path, required=True)
p.add_argument('--package', type=Path, required=True)
p.add_argument('--guest-test', type=Path, required=True)
p.add_argument('--guest-test-result', type=Path, required=True)
p.add_argument('--port-result', type=Path, required=True)
p.add_argument('--output', type=Path, required=True)
a = p.parse_args()
try:
    result = validate(load(a.evidence), package=a.package, guest_test=a.guest_test,
                      guest_test_result=a.guest_test_result,
                      port_result=a.port_result)
except Exception as error:
    result = {'result': 'FAIL', 'error': str(error)}
write_result(a.output, result)
print(json.dumps(result, indent=2))
raise SystemExit(result.get('result') != 'PASS_LIVE_STATIC_PV_IO_AND_UNPUBLISH_EVIDENCE')
