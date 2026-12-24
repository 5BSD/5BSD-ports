"""Exercise the staged serial-port discovery command with simulated devinfo."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

command = Path(sys.argv[1]).resolve()
stage = Path(sys.argv[2]).resolve()
with tempfile.TemporaryDirectory(prefix='pyserial-cli-') as temp:
    root = Path(temp)
    (root / 'sitecustomize.py').write_text('''\
import glob
import os
from pathlib import Path
import subprocess
import sys
import types
import serial

stage = Path(os.environ['PYSERIAL_TEST_STAGE']).resolve()
try:
    Path(serial.__file__).resolve().relative_to(stage)
except ValueError:
    sys.stderr.write('serial module was not imported from the stage\\n')
    sys.stderr.flush()
    os._exit(1)
original_glob = glob.glob
original_run = subprocess.run

def fake_glob(pattern, *args, **kwargs):
    if pattern == '/dev/cua*':
        return ['/dev/cuaU7.0', '/dev/cuaU7.0.init', '/dev/cuau0']
    return original_glob(pattern, *args, **kwargs)

def fake_run(args, *positional, **kwargs):
    if args == ['/usr/sbin/devinfo', '-rv']:
        if os.environ.get('PYSERIAL_TEST_NO_DEVINFO'):
            raise OSError('simulated unavailable devinfo')
        return types.SimpleNamespace(stdout=(
            b'ucom0 vendor=0x303a product=0x1001 sernum="ESP_TEST" '
            b'ugen=ugen0.7 ttyname=U7 ttyports=1\\n'
            b'legacy ttyname=u0\\n'))
    return original_run(args, *positional, **kwargs)

glob.glob = fake_glob
subprocess.run = fake_run
''', encoding='utf-8')
    env = os.environ.copy()
    env['PYSERIAL_TEST_STAGE'] = str(stage)
    env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')

    def run(*args, no_devinfo=False):
        child_env = env.copy()
        child_env.pop('PYSERIAL_TEST_NO_DEVINFO', None)
        if no_devinfo:
            child_env['PYSERIAL_TEST_NO_DEVINFO'] = '1'
        result = subprocess.run([sys.executable, str(command), *args], env=child_env,
                                capture_output=True, text=True, timeout=120)
        if result.returncode:
            raise AssertionError(f'pyserial-ports failed: {result.stdout}{result.stderr}')
        return result

    output = run('-v')
    if '/dev/cuaU7.0' not in output.stdout or '/dev/cuau0' not in output.stdout:
        raise AssertionError('serial discovery did not list both devices')
    if '/dev/cuaU7.0.init' in output.stdout:
        raise AssertionError('serial discovery listed the initialization node')
    if '303A:1001' not in output.stdout or 'ESP_TEST' not in output.stdout:
        raise AssertionError('serial discovery omitted USB identification')
    if '2 ports found' not in output.stderr:
        raise AssertionError('serial discovery reported the wrong port count')
    filtered = run('-q', 'ESP_TEST')
    if filtered.stdout.strip() != '/dev/cuaU7.0' or filtered.stderr:
        raise AssertionError('serial discovery did not filter by USB serial number')
    empty = run('-q', 'NO_MATCH_EXPECTED')
    if empty.stdout or empty.stderr:
        raise AssertionError('serial discovery returned an unexpected filtered port')
    fallback = run('-v', no_devinfo=True)
    if '/dev/cuaU7.0' not in fallback.stdout or '/dev/cuau0' not in fallback.stdout:
        raise AssertionError('serial discovery lost device paths without devinfo')
    if '303A:1001' in fallback.stdout or '/dev/cuaU7.0.init' in fallback.stdout:
        raise AssertionError('serial discovery returned invalid fallback metadata')
    if '2 ports found' not in fallback.stderr:
        raise AssertionError('serial fallback reported the wrong port count')
print('staged pyserial-ports lists, identifies, filters, and falls back for simulated FreeBSD devices')
