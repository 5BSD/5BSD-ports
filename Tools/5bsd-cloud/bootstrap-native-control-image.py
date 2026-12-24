#!/usr/bin/env python3.12
"""Run the canonical copy with python3.12 -I -B to verify local modules."""
import hashlib
import os
from pathlib import Path
import runpy
import sys

FILES = ('build-native-control-image.py', 'native_control_install.py',
         'native_control_package_set.py', 'native_control_plane_provenance.py',
         'prepare-native-control-packages.py', 'package_runtime_dependencies.py',
         'worker_base_repository.py', 'worker_kernel.py', 'worker_mtree.py',
         'worker_provenance.py', 'worker_rootfs.py', 'worker_packages.py',
         'worker_package_build_provenance.py', 'crio_build_provenance.py')


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def check_modules(local, canonical):
    local, canonical = Path(local), Path(canonical)
    if local.is_symlink() or canonical.is_symlink():
        raise ValueError('indirect module directory')
    for name in FILES:
        a, b = local / name, canonical / name
        if a.is_symlink() or b.is_symlink() or not a.is_file() or not b.is_file() or sha(a) != sha(b):
            raise ValueError('local module differs from canonical: ' + name)


def main():
    if not sys.flags.isolated:
        raise SystemExit('run bootstrap using python3.12 -I -B')
    if len(sys.argv) < 4 or sys.argv[2] != '--':
        raise SystemExit('usage: bootstrap-native-control-image.py LOCAL_TOOLS -- builder-arguments')
    local = Path(sys.argv[1]).absolute()
    canonical = Path('/usr/obj/5BSD-ports-k8s-integration-r2/Tools/5bsd-cloud')
    if Path(__file__).resolve() != canonical / 'bootstrap-native-control-image.py':
        raise SystemExit('invoke canonical bootstrap, not a local copy')
    if (local.resolve() != local or not local.is_relative_to('/mnt/workdisk') or
            not os.path.ismount('/mnt/workdisk')):
        raise SystemExit('local modules require mounted /mnt/workdisk')
    check_modules(local, canonical)
    # Ignore inherited PYTHONPATH/current directory for imports after validation.
    sys.path[:] = [str(local)] + [p for p in sys.path if p and p != os.getcwd()
                                  and (p.startswith('/usr/local/lib/python') or p.startswith('/usr/lib/python'))]
    os.environ['5BSD_NATIVE_TOOLS_ROOT'] = str(local)
    sys.argv = [str(local / 'build-native-control-image.py')] + sys.argv[3:]
    runpy.run_path(sys.argv[0], run_name='__main__')


if __name__ == '__main__':
    main()
