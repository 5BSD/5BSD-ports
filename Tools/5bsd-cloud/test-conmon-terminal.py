#!/usr/bin/env python3.12
"""Exercise terminal passthrough and attach using an already-built conmon."""
import argparse
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time

parser = argparse.ArgumentParser()
parser.add_argument('--binary', required=True, type=Path)
args = parser.parse_args()
binary = args.binary.resolve(strict=True)
fixtures = Path(__file__).resolve().parent

def command(p, runtime, log):
    return [str(binary), '--sync', '--cid', 'case', '--cuuid', 'case',
            '--runtime', str(fixtures / runtime), '--log-path', str(log),
            '--container-pidfile', str(p / 'pid'), '--bundle', str(p),
            '--persist-dir', str(p)]

def environment():
    return dict(os.environ, G_DEBUG='fatal-warnings')

for case, terminal in (('early', False), ('delayed', False), ('early', True), ('delayed', True)):
    with tempfile.TemporaryDirectory(prefix='cmon-terminal-') as name:
        p = Path(name)
        env = dict(environment(), CASE=case)
        cmd = command(p, 'conmon-exit-runtime.py', 'passthrough')
        if terminal:
            cmd += ['--terminal']
        result = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        assert result.returncode == 37 and (p / 'exit').read_text() == '37', (case, terminal, result.returncode, result.stderr)
        print('PASS passthrough', case, 'terminal', terminal, flush=True)

for backpressure in (False, True):
    with tempfile.TemporaryDirectory(prefix='cmon-attach-') as name:
        p = Path(name)
        runtime = 'conmon-backpressure-runtime.py' if backpressure else 'conmon-attach-runtime.py'
        env = dict(environment(), RESULT_PATH=str(p / 'result'), RELEASE_PATH=str(p / 'release'))
        cmd = command(p, runtime, p / 'log') + ['--terminal', '--stdin', '--full-attach']
        proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 15
            while not (p / 'pid').exists() or not (p / 'attach').exists():
                if proc.poll() is not None:
                    raise RuntimeError('conmon exited before attach: %s' % proc.returncode)
                if time.monotonic() > deadline:
                    raise TimeoutError('conmon attach did not become ready')
                time.sleep(.02)
            with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as sock:
                sock.settimeout(15)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 8192)
                sock.connect(str(p / 'attach'))
                payload = b'abcdefgh' * 32768 if backpressure else b'delayed-input\n'
                errors = []
                def send():
                    try:
                        for i in range(0, len(payload), 2048):
                            sock.sendall(payload[i:i + 2048])
                    except Exception as exc:
                        errors.append(exc)
                sender = threading.Thread(target=send, daemon=True)
                sender.start()
                if backpressure:
                    time.sleep(.3)
                    assert sender.is_alive(), 'sender did not encounter backpressure'
                    (p / 'release').touch()
                sender.join(timeout=15)
                assert not sender.is_alive() and not errors, errors
                _, stderr = proc.communicate(timeout=15)
            assert proc.returncode == 37 and (p / 'exit').read_text() == '37', (proc.returncode, stderr)
            assert (p / 'result').read_bytes() == payload
            print('PASS delayed attach', 'backpressure' if backpressure else 'small input', flush=True)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()
