"""Unprivileged real-child descriptor tests against staged rootwrap."""
import ctypes
import errno
import os
import pathlib
import resource
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

from oslo_rootwrap import cmd

assert pathlib.Path(cmd.__file__).resolve().is_relative_to(pathlib.Path(sys.argv[1]).resolve())
if len(sys.argv) > 2:
    mode = sys.argv[2]
    high = tuple(map(int, sys.argv[3:]))
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    assert soft >= 128 and hard >= max(high) + 1
    if mode == 'already-low':
        resource.setrlimit(resource.RLIMIT_NOFILE, (128, hard))
    else:
        assert mode == 'lower-in-rootwrap' and soft > 128
    called = []
    def checked_filters(*args):
        for fd in high:
            try:
                os.fstat(fd)
            except OSError as exc:
                assert exc.errno == errno.EBADF
            else:
                raise AssertionError(f'inherited descriptor {fd} was not closed')
        called.append(True)
        return []
    config = SimpleNamespace(rlimit_nofile=128, use_syslog=False, filters_path=[])
    with mock.patch.object(cmd.wrapper, 'RootwrapConfig', return_value=config), \
         mock.patch.object(cmd.wrapper, 'load_filters', side_effect=checked_filters), \
         mock.patch.object(cmd, 'run_one_command') as run, \
         mock.patch.object(sys, 'argv', ['rootwrap', '/nonexistent', 'test']):
        cmd.main()
        assert called and run.called
    sys.exit(0)

assert sys.platform.startswith('freebsd')
import fcntl
read_fd, write_fd = os.pipe()
dir_fd = os.open('/tmp', os.O_RDONLY)
sock_a, sock_b = socket.socketpair()
high = []
try:
    with tempfile.TemporaryFile() as file:
        for fd in (read_fd, dir_fd, sock_a.fileno(), file.fileno()):
            high.append(fcntl.fcntl(fd, fcntl.F_DUPFD, 256))
        for mode in ('already-low', 'lower-in-rootwrap'):
            result = subprocess.run(
                [sys.executable, __file__, sys.argv[1], mode, *map(str, high)],
                pass_fds=high, timeout=30, check=False,
            )
            assert result.returncode == 0, result.returncode
        # Exercise real config loading and filters without elevating privileges.
        with tempfile.TemporaryDirectory() as tmp:
            filters = pathlib.Path(tmp) / 'filters'
            filters.mkdir()
            (filters / 'test.filters').write_text(
                '[Filters]\ntrue: CommandFilter, /usr/bin/true, root\n'
            )
            config = pathlib.Path(tmp) / 'rootwrap.conf'
            config.write_text(
                f'[DEFAULT]\nfilters_path={filters}\n'
                'exec_dirs=/usr/bin\nrlimit_nofile=128\n'
            )
            child = (
                'import resource; soft,hard=resource.getrlimit(resource.RLIMIT_NOFILE); '
                'resource.setrlimit(resource.RLIMIT_NOFILE,(128,hard)); '
                'from oslo_rootwrap.cmd import main; main()'
            )
            for command, status in (('true', 0), ('false', 99)):
                result = subprocess.run(
                    [sys.executable, '-c', child, str(config), command],
                    pass_fds=high, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    timeout=30, check=False,
                )
                assert result.returncode == status, (command, result.returncode, result.stderr)
finally:
    for fd in high + [read_fd, write_fd, dir_fd]:
        os.close(fd)
    sock_a.close()
    sock_b.close()

# A failed native close must prevent rule loading and command dispatch.
config = SimpleNamespace(rlimit_nofile=128, use_syslog=False, filters_path=[])
libc = mock.MagicMock()
libc.close_range.return_value = -1
ctypes.set_errno(errno.EIO)
with mock.patch.object(ctypes, 'CDLL', return_value=libc), \
     mock.patch.object(cmd.wrapper, 'RootwrapConfig', return_value=config), \
     mock.patch.object(cmd.wrapper, 'load_filters') as load, \
     mock.patch.object(cmd.resource, 'getrlimit', return_value=(128, 1024)), \
     mock.patch.object(cmd.resource, 'setrlimit') as set_limit, \
     mock.patch.object(cmd, 'run_one_command') as run, \
     mock.patch.object(sys, 'argv', ['rootwrap', '/nonexistent', 'test']):
    try:
        cmd.main()
    except OSError as exc:
        assert exc.errno == errno.EIO
    else:
        raise AssertionError('failed descriptor closure did not abort')
    load.assert_not_called()
    set_limit.assert_not_called()
    run.assert_not_called()
with mock.patch.object(ctypes, 'CDLL', return_value=object()):
    try:
        cmd._close_freebsd_fds(128)
    except AttributeError:
        pass  # Missing native API stops before a rule can run.
    else:
        raise AssertionError('missing close_range unexpectedly accepted')

for value in (-1, 0, 2, 2**32):
    try:
        cmd._close_freebsd_fds(value)
    except ValueError:
        pass
    else:
        raise AssertionError(f'invalid descriptor limit {value} accepted')
print('rootwrap closes inherited high descriptors; closure errors stop dispatch')
