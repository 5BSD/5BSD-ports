"""Verify Python callback failures cannot abort the interpreter."""
import os
from pathlib import Path
import resource
import subprocess
import sys

import jsonschema_rs

stage = Path(sys.argv[1]).resolve()
if not Path(jsonschema_rs.__file__).resolve().is_relative_to(stage):
    raise SystemExit('jsonschema_rs was not imported from the stage')
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

code = r'''
import sys
from jsonschema_rs import JsonTextValidator, number_format, validator_for

class Record:
    def __init__(self, *args):
        pass
    def validate(self, instance):
        pass

def fail(_):
    raise ValueError('callback error')

mode = sys.argv[1]
if mode == 'format':
    validator = validator_for({'format': 'number'}, formats={'number': number_format(fail)}, validate_formats=True)
    try:
        validator.is_valid(42)
    except ValueError as error:
        if str(error) != 'callback error':
            raise
    else:
        raise SystemExit('format callback did not raise ValueError')
else:
    get_limit = getattr(sys, 'get_int_max_str_digits', None)
    if get_limit is None:
        print('integer conversion limit unavailable; skipped')
        raise SystemExit(0)
    limit = get_limit()
    if not limit:
        sys.set_int_max_str_digits(4300)
        limit = get_limit()
    text = '{"n": ' + '1' * (limit + 1) + '}'
    validator = JsonTextValidator({'properties': {'n': {'record': True}}}, keywords={'record': Record})
    try:
        result = getattr(validator, mode)(text)
        if mode == 'iter_errors':
            list(result)
    except ValueError as error:
        if 'Exceeds the limit' not in str(error):
            raise
    else:
        raise SystemExit(mode + ' did not raise ValueError')
'''
for mode in ('format', 'is_valid', 'validate', 'iter_errors', 'evaluate'):
    result = subprocess.run([sys.executable, '-c', code, mode], capture_output=True,
                            text=True, timeout=120, env=os.environ.copy())
    if result.returncode:
        raise SystemExit(f'{mode}: callback error test failed ({result.returncode})\n'
                         f'{result.stdout}{result.stderr}')
    if result.stdout.strip():
        print(f'{mode}: {result.stdout.strip()}')
    else:
        print(f'{mode}: callback error handled')
