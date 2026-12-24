#!/usr/bin/env python3
"""Bounded disposable-guest port-forward probe; invoked by maintained host runner."""
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request


def interrupted(signum, frame):
    raise RuntimeError('guest probe interrupted by signal ' + str(signum))


def main():
    if not Path('/etc/5bsd-cloud-disposable').is_file():
        raise RuntimeError('disposable Linux control plane marker required')
    kubectl, pod = sys.argv[1:]
    if not re.fullmatch(r'/[a-zA-Z0-9_./-]+', kubectl) or not re.fullmatch('[a-z][a-z0-9-]{0,63}', pod):
        raise RuntimeError('invalid probe arguments')
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    result = {'responses': [], 'forwarder_stopped': False, 'listener_closed': False}
    process = None
    port = None
    with tempfile.TemporaryDirectory(prefix='5bsd-port-forward-') as directory:
        outpath, errpath = Path(directory) / 'stdout', Path(directory) / 'stderr'
        with outpath.open('w') as out, errpath.open('w') as err:
            try:
                env = dict(os.environ, KUBECTL_PORT_FORWARD_WEBSOCKETS='true')
                process = subprocess.Popen([kubectl, '--kubeconfig=/etc/kubernetes/admin.conf', '--request-timeout=90s', '-v=8',
                                            '-n', 'cloud-test', 'port-forward', '--address=127.0.0.1', 'pod/' + pod, '0:8080'],
                                           stdout=out, stderr=err, env=env, stdin=subprocess.DEVNULL)
                result['pid'] = process.pid
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    match = re.search(r'Forwarding from 127\.0\.0\.1:(\d+) -> 8080', outpath.read_text())
                    if match:
                        port = int(match[1])
                        result['port'] = port
                        break
                    if process.poll() is not None:
                        raise RuntimeError('forwarder exited before listening')
                    time.sleep(0.5)
                if port is None:
                    raise RuntimeError('forwarder startup observation deadline')
                # Each request creates a separate connection/forwarded stream.
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for number in range(3):
                    with opener.open('http://127.0.0.1:' + str(port) + '/port-forward-' + str(number), timeout=15) as response:
                        result['responses'].append({'status': response.status, 'body': json.loads(response.read(8192))})
            except Exception as exc:
                result['error'] = str(exc)
            finally:
                if process is not None:
                    if process.poll() is None:
                        process.terminate()
                    try:
                        process.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        result['forced_kill'] = True
                        process.kill()
                        process.wait(timeout=10)
                    result['exit_code'] = process.returncode
                    result['forwarder_stopped'] = process.poll() is not None
                if port is not None:
                    try:
                        with socket.create_connection(('127.0.0.1', port), timeout=5):
                            pass
                    except ConnectionRefusedError:
                        result['listener_closed'] = True
                    except OSError as exc:
                        result['listener_observation_error'] = str(exc)
        # The host filters verbose logs before persisting evidence.
        result['transport_stderr'] = errpath.read_text()
    print(json.dumps(result))


if __name__ == '__main__':
    main()
