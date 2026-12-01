#!/usr/bin/env python3.12
"""Queue one command using fresh nonblocking lockf attempts; never retry entered work."""
import argparse
import hashlib
import json
import math
import os
import shutil
from pathlib import Path
import subprocess
import sys
import time
import uuid

LOCK = '/usr/obj/5BSD-heavy-build.lock'


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write(path, value, exclusive=False):
    data = (json.dumps(value, indent=2) + '\n').encode()
    flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def source_state(root):
    def git(*args):
        return subprocess.check_output(['git', '-C', root, *args])
    untracked = {}
    for raw in git('ls-files', '--others', '--exclude-standard', '-z').split(b'\0'):
        if not raw:
            continue
        name = os.fsdecode(raw)
        path = Path(root) / name
        if path.is_symlink() or not path.is_file():
            raise ValueError('unsupported untracked source input: ' + name)
        untracked[name] = digest(path)
    return {'head': git('rev-parse', 'HEAD').decode().strip(),
            'diff_sha256': hashlib.sha256(git('diff', '--binary', 'HEAD')).hexdigest(),
            'index_sha256': hashlib.sha256(git('diff', '--cached', '--binary')).hexdigest(),
            'untracked': untracked}


def entered(request_path, attempt, token, expected_request=None):
    request_path = Path(request_path)
    work = request_path.parent
    marker = work / ('entered-' + str(attempt) + '.json')
    # EX_IOERR rather than EX_TEMPFAIL: an unrecordable entry must never retry.
    try:
        raw = request_path.read_bytes()
        if expected_request is not None and hashlib.sha256(raw).hexdigest() != expected_request:
            raise ValueError('queued request changed before entry')
        request = json.loads(raw)
        if request['token'] != token:
            raise ValueError('wrong entry token')
        write(marker, {'token': token, 'attempt': attempt, 'pid': os.getpid(),
                       'request_sha256': digest(request_path), 'entered_at': time.time()}, True)
    except Exception as error:
        print('entry marker failed: ' + repr(error), file=sys.stderr)
        return 74
    result = {'result': 'FAIL_BEFORE_COMMAND', 'attempt': attempt, 'command': request['command']}
    try:
        for path, sha in request['inputs_sha256'].items():
            if digest(path) != sha:
                raise ValueError('queued input changed: ' + path)
        if request.get('source') is not None and source_state(request['source']) != request['source_state']:
            raise ValueError('source changed while queued')
        result['started_at'] = time.time()
        write(work / 'command-started.json', result, True)
        # The queue process uses 077 for private receipts, but that must not
        # silently change build/test behavior in child processes. Restore the
        # caller's umask just for the command, then restore receipt privacy.
        command_umask = request.get('command_umask', 0o022)
        if isinstance(command_umask, bool) or not isinstance(command_umask, int) or not 0 <= command_umask <= 0o777:
            raise ValueError('invalid command umask')
        previous_umask = os.umask(command_umask)
        try:
            completed = subprocess.run(request['command'], cwd=request['cwd'])
        finally:
            os.umask(previous_umask)
        result.update(result='COMMAND_PASS' if completed.returncode == 0 else 'COMMAND_FAIL',
                      exit_code=completed.returncode)
        code = completed.returncode if completed.returncode >= 0 else 128 - completed.returncode
    except Exception as error:
        result['error'] = repr(error)
        code = 74
    result['finished_at'] = time.time()
    write(work / 'child-result.json', result, True)
    return code


def run_queue(work, request, timeout, interval=10, launcher=None, monotonic=time.monotonic, sleep=time.sleep):
    """launcher is injected only by offline tests; CLI always invokes system lockf."""
    if launcher is None:
        def launcher(command, log):
            with log.open('wb') as output:
                return subprocess.run(command, stdout=output, stderr=subprocess.STDOUT).returncode
    if not math.isfinite(timeout) or not math.isfinite(interval) or timeout < 0 or interval <= 0 or interval > 10:
        raise ValueError('invalid wait deadline/poll interval')
    request_path = work / 'request.json'
    write(request_path, request, True)
    expected_request = digest(request_path)
    deadline = monotonic() + timeout
    attempt = 0
    result = {'result': 'WAITING', 'command': request['command'], 'lock': request['lock'],
              'request_sha256': expected_request, 'timeout_seconds': timeout, 'attempts': []}
    write(work / 'result.json', result)
    while True:
        attempt += 1
        command = [request['lockf'], '-k', '-t', '0', request['lock'], sys.executable,
                   str(Path(__file__).resolve()), '--entered', str(request_path), str(attempt), request['token'], expected_request]
        start = monotonic()
        rc = launcher(command, work / ('attempt-' + str(attempt) + '.log'))
        marker = work / ('entered-' + str(attempt) + '.json')
        record = {'attempt': attempt, 'lock_command': command, 'exit_code': rc,
                  'elapsed_seconds': monotonic() - start, 'entered': marker.exists()}
        result['attempts'].append(record)
        if marker.exists():
            try:
                entry = json.loads(marker.read_text())
                if (entry['token'] != request['token'] or entry['attempt'] != attempt or
                    entry['request_sha256'] != expected_request or digest(request_path) != expected_request):
                    raise ValueError('entry/request identity mismatch')
                child = json.loads((work / 'child-result.json').read_text())
                result['child'] = child
                result['result'] = 'PASS' if rc == 0 and child['result'] == 'COMMAND_PASS' and child['exit_code'] == 0 else 'FAIL_ENTERED'
            except Exception as error:
                result.update(result='FAIL_ENTERED', error=repr(error))
            break
        if rc != 75:
            result['result'] = 'FAIL_NOT_ENTERED'
            break
        if monotonic() >= deadline:
            result['result'] = 'WAIT_TIMEOUT'
            break
        write(work / 'result.json', result)
        sleep(min(interval, max(0, deadline - monotonic())))
        if monotonic() >= deadline:
            result['result'] = 'WAIT_TIMEOUT'
            break
    result['finished_at'] = time.time()
    write(work / 'result.json', result)
    return result


def main():
    if len(sys.argv) == 6 and sys.argv[1] == '--entered':
        return entered(sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--timeout', type=float, default=7200)
    parser.add_argument('--poll', type=float, default=10)
    parser.add_argument('--lock', default=LOCK)
    parser.add_argument('--source', help='actual source checkout to snapshot, when applicable')
    parser.add_argument('--input', action='append', default=[])
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command or not math.isfinite(args.timeout) or not math.isfinite(args.poll) or args.timeout < 0 or not 0 < args.poll <= 10:
        parser.error('command and nonnegative deadline / polling interval (0,10] required')
    work = args.work.resolve()
    if not work.is_relative_to('/usr/obj') or work.exists():
        parser.error('new private work directory under /usr/obj required')
    if not Path(args.lock).is_absolute():
        parser.error('absolute lock path required')
    command_umask = os.umask(0o077)
    work.mkdir(mode=0o700)
    try:
        lockf = shutil.which('lockf')
        if lockf is None:
            raise ValueError('system lockf unavailable')
        lockf = str(Path(lockf).resolve(strict=True))
        if not lockf.startswith(('/usr/bin/', '/usr/sbin/')):
            raise ValueError('system lockf required')
        inputs = [lockf, str(Path(__file__).resolve()), *[str(Path(p).resolve(strict=True)) for p in args.input]]
        request = {'token': uuid.uuid4().hex, 'command': command, 'cwd': os.getcwd(),
                   'command_umask': command_umask,
                   'source': str(Path(args.source).resolve(strict=True)) if args.source else None, 'lock': args.lock, 'lockf': lockf,
                   'inputs_sha256': {path: digest(path) for path in inputs}}
        request['source_state'] = source_state(request['source']) if request['source'] else None
        result = run_queue(work, request, args.timeout, args.poll)
    except Exception as error:
        result = {'result': 'FAIL', 'error': repr(error)}
        write(work / 'result.json', result)
    print(json.dumps(result, indent=2))
    return 0 if result['result'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
