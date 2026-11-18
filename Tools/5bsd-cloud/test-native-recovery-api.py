#!/usr/bin/env python3.12
"""Exercise recovery API error propagation, safe evidence and no mutation retry."""
import argparse
import ast
import hashlib
import io
import json
from pathlib import Path
import time
from types import SimpleNamespace
import urllib.error
import urllib.request

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--runner', type=Path, required=True)
p.add_argument('--work', type=Path, required=True)
a = p.parse_args()
w = a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):
    p.error('new /usr/obj work directory required')
w.mkdir(mode=0o700)
source = a.runner.read_text()
node = next(x for x in ast.parse(source).body if isinstance(x, ast.FunctionDef) and x.name == 'api')
code = compile(ast.Module(body=[node], type_ignores=[]), str(a.runner), 'exec')
results = []
for label, method, path, failure in [
    ('json_success', 'GET', '/api/v1/nodes', None),
    ('readiness_http_error', 'GET', '/readyz?verbose', urllib.error.HTTPError('https://fixture', 500, 'unhealthy', {}, io.BytesIO(b'[-]etcd failed\n'))),
    ('mutation_timeout', 'POST', '/apis/batch/v1/namespaces/fixture/jobs', TimeoutError('read timed out')),
    ('mutation_http_error', 'POST', '/apis/batch/v1/namespaces/fixture/jobs', urllib.error.HTTPError('https://fixture', 409, 'conflict', {}, io.BytesIO(b'SECRET_RESPONSE'))),
]:
    case = w / label
    case.mkdir(mode=0o700)
    calls = []
    def urlopen(req, **kwargs):
        calls.append((req.method, kwargs['timeout']))
        if failure is not None:
            raise failure
        response = io.BytesIO(b'{"items":[]}')
        response.status = 200
        return response
    fake = SimpleNamespace(request=SimpleNamespace(Request=urllib.request.Request, urlopen=urlopen), error=urllib.error)
    env = {'urllib': fake, 'json': json, 'time': time, 'context': object(), 'w': case}
    exec(code, env)
    caught = None
    try:
        value = env['api'](method, path, {'secret': 'SECRET_REQUEST'} if method == 'POST' else None)
    except Exception as e:
        caught = e
    if caught is not failure:
        raise AssertionError(label + ': original exception was not preserved')
    if failure is None and value != {'items': []}:
        raise AssertionError('JSON response changed')
    if calls != [(method, 15)]:
        raise AssertionError(label + ': request retried or timeout changed')
    evidence = (case / 'api-requests.jsonl').read_text()
    if 'SECRET_REQUEST' in evidence or 'SECRET_RESPONSE' in evidence:
        raise AssertionError('sensitive body recorded')
    row = json.loads(evidence)
    if row['method'] != method or row['path'] != path or row['elapsed_seconds'] < 0:
        raise AssertionError('missing operation evidence')
    if label == 'readiness_http_error' and (row['status'] != 500 or row['readiness_body'] != '[-]etcd failed\n'):
        raise AssertionError('readiness failure details lost')
    results.append({'case': label, 'result': 'PASS', 'requests': len(calls)})
r = {'result': 'PASS', 'scope': 'Actual API helper with simulated transport; not live cluster qualification', 'runner_sha256': hashlib.sha256(source.encode()).hexdigest(), 'cases': results}
(w / 'result.json').write_text(json.dumps(r, indent=2) + '\n')
print(json.dumps(r, indent=2))
