"""Install a previously revalidated CP package set into a disposable root."""
from pathlib import Path
import subprocess

from worker_base_repository import REPO_ID, write_isolated_repo_config
from worker_packages import _is_disposable_package_root, clear_package_conflicts

REQUIRED = {'coreos-etcd36', 'kubeadm', 'kubectl', 'kubernetes-control-plane'}


def install_control_packages(pkg_static, root, repo_root, archives, *, runner=subprocess.run):
    root_input = Path(root).absolute()
    root = root_input.resolve(strict=True)
    if root != root_input or not root.is_dir() or not _is_disposable_package_root(root):
        raise ValueError('disposable root under /usr/obj or mounted workdisk required')
    pkg_static = Path(pkg_static).resolve(strict=True)
    if not archives:
        raise ValueError('verified package archive list required')
    config = write_isolated_repo_config(root, repo_root)
    common = [str(pkg_static), '-r', str(root), '-o', 'REPOS_DIR=' + str(config)]
    update = common + ['update', '--force']
    base = common + ['install', '--no-repo-update', '--yes', '--no-scripts', '-r', REPO_ID, '5BSD-set-base']
    add = common + ['add', '--force', '--no-scripts', *map(str, archives)]
    check = common + ['check', '-d', '-a']
    query = common + ['query', '-a', '%n']
    runner(update, check=True, cwd=str(root.parent))
    runner(base, check=True, cwd=str(root.parent))
    clear_package_conflicts(root, archives)
    runner(add, check=True, cwd=str(root.parent))
    runner(check, check=True, cwd=str(root.parent))
    result = runner(query, check=True, cwd=str(root.parent), capture_output=True, text=True)
    registered = set(result.stdout.splitlines())
    missing = (REQUIRED | {'5BSD-set-base'}) - registered
    if missing:
        raise ValueError('missing package registrations: ' + ', '.join(sorted(missing)))
    return {'repository_update_command': update, 'base_install_command': base,
            'control_install_command': add, 'dependency_check_command': check,
            'registered_packages': sorted(registered)}
