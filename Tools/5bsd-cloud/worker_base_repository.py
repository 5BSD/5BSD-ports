"""Fail-closed pinning of the source-matched base pkg repository."""
import hashlib
import json
from pathlib import Path
import subprocess


SCHEMA = 'org.5bsd.system-package-repository-provenance.v1'
REPO_PARENT = Path('/usr/obj/usr/src/repo/FreeBSD:16:amd64')
REPO_ID = '5BSD-base'


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


BASE_REPOSITORY_LINKS = ('latest-built', 'candidate-built')


def verify_base_repository(source_evidence, source_provenance, repo_receipt, link_name='latest-built'):
    """Pin latest-built (or, when asked, candidate-built) and verify system-packages' source/catalog receipt.

    Required receipt fields are intentionally emitted by build-bsd, not by
    this consumer: schema, record, abi, generation, repository_root,
    source_provenance_sha256, source_identity, package_set_identity, and
    catalog_files (relative path -> SHA256). The package set identity names
    the 5BSD-set-base package/version/hash.
    """
    receipt_path = Path(repo_receipt).absolute()
    if receipt_path.is_symlink():
        raise ValueError('base repository receipt must not be a symlink')
    receipt_path = receipt_path.resolve(strict=True)
    if not receipt_path.is_relative_to('/usr/obj') or not receipt_path.is_file():
        raise ValueError('base repository receipt must be a regular file under /usr/obj')
    receipt = json.loads(receipt_path.read_text())
    if receipt.get('schema') != SCHEMA or receipt.get('record') != 'system-packages':
        raise ValueError('build-bsd system-packages repository receipt required')
    if receipt.get('abi') != 'FreeBSD:16:amd64':
        raise ValueError('base repository ABI does not match worker')
    source = Path(source_provenance).resolve(strict=True)
    if sha256(source) != source_evidence['receipt_sha256']:
        raise ValueError('source provenance receipt changed after verification')
    if receipt.get('source_provenance_sha256') != source_evidence['receipt_sha256']:
        raise ValueError('base repository was built from a different source receipt')
    identity = {key: source_evidence.get(key) for key in (
        'source_root', 'git_commit', 'git_branch', 'worktree', 'status_sha256',
        'tracked_diff_sha256', 'untracked_files_sha256')}
    if (not identity['source_root'] or not identity['git_commit']
            or not identity['git_branch'] or not identity['worktree']
            or any(not isinstance(identity[key], str) or len(identity[key]) != 64
                   for key in ('status_sha256', 'tracked_diff_sha256',
                               'untracked_files_sha256'))):
        raise ValueError('staged source identity is incomplete for repository matching')
    if receipt.get('source_identity') != identity:
        raise ValueError('base repository source identity does not match staged base')
    generation = receipt.get('generation')
    if not isinstance(generation, str) or not generation or Path(generation).name != generation:
        raise ValueError('invalid base repository generation')
    if link_name not in BASE_REPOSITORY_LINKS:
        raise ValueError('unsupported base repository link: ' + str(link_name))
    latest = REPO_PARENT / link_name
    if not latest.is_symlink():
        raise ValueError('base repository ' + link_name + ' generation is missing')
    try:
        resolved = latest.resolve(strict=True)
    except OSError as error:
        raise ValueError('base repository ' + link_name + ' generation is stale') from error
    if resolved.parent != REPO_PARENT or resolved.name != generation or not resolved.is_dir():
        raise ValueError('base repository receipt is stale for ' + link_name)
    if receipt.get('repository_root') != str(resolved):
        raise ValueError('base repository receipt names a different generation path')
    files = receipt.get('catalog_files')
    if not isinstance(files, dict) or not files:
        raise ValueError('base repository catalog/meta hashes are missing')
    required = {'meta', 'meta.conf', 'packagesite.pkg', 'data.pkg'}
    if not required.issubset(files):
        raise ValueError('base repository catalog/meta hash set is incomplete')
    for rel, digest in files.items():
        path = Path(rel)
        if path.is_absolute() or '..' in path.parts or not isinstance(digest, str) or len(digest) != 64:
            raise ValueError('invalid base repository catalog hash record')
        target = resolved / path
        if target.is_symlink() or not target.is_file() or sha256(target) != digest:
            raise ValueError('base repository catalog/meta hash mismatch: ' + rel)
    base = receipt.get('package_set_identity')
    if not isinstance(base, dict) or base.get('name') != '5BSD-set-base':
        raise ValueError('base package-set identity is missing')
    archive = base.get('file')
    if not isinstance(archive, str) or Path(archive).name != archive:
        raise ValueError('invalid 5BSD-set-base archive identity')
    package = resolved / archive
    if package.is_symlink() or not package.is_file() or sha256(package) != base.get('sha256'):
        raise ValueError('5BSD-set-base archive hash mismatch')
    try:
        manifest = json.loads(subprocess.check_output(
            ['tar', '-xOf', str(package), '+COMPACT_MANIFEST'], text=True))
    except (subprocess.CalledProcessError, json.JSONDecodeError) as error:
        raise ValueError('5BSD-set-base archive manifest is unreadable') from error
    if (manifest.get('name') != '5BSD-set-base'
            or manifest.get('version') != base.get('version')
            or manifest.get('abi') not in ('FreeBSD:16:amd64', 'FreeBSD:16:*')):
        raise ValueError('5BSD-set-base archive identity mismatch')
    return {'receipt': str(receipt_path), 'receipt_sha256': sha256(receipt_path),
            'generation': generation, 'repository_root': str(resolved),
            'package_set_identity': base, 'catalog_files': files}


def write_isolated_repo_config(root, repo_root):
    """Create a private pkg repo config pinned to one immutable generation."""
    config = Path(root) / 'var' / 'tmp' / 'worker-pkg-repos'
    config.mkdir(parents=True, exist_ok=True)
    entry = config / '5BSD-base.conf'
    entry.write_text('5BSD-base: {\n  url: "file://' + str(repo_root)
                     + '",\n  enabled: yes\n}\n')
    return config


def install_base_then_worker_packages(pkg_static, root, repo_root, archives, *, runner=subprocess.run):
    """Register base first, then add worker archives and check dependency closure."""
    root = Path(root).resolve(strict=True)
    config = write_isolated_repo_config(root, repo_root)
    common = [str(Path(pkg_static).resolve(strict=True)), '-r', str(root),
              '-o', 'REPOS_DIR=' + str(config)]
    # A fresh root has no pkg catalog. Bootstrap only the pinned local repo
    # before using --no-repo-update for package installation.
    update_cmd = common + ['update', '--force']
    runner(update_cmd, check=True, cwd=str(root.parent))
    base_cmd = common + ['install', '--no-repo-update', '--yes', '--no-scripts',
                         '-r', REPO_ID, '5BSD-set-base']
    runner(base_cmd, check=True, cwd=str(root.parent))
    from worker_packages import install_worker_packages
    worker_cmd = install_worker_packages(pkg_static, root, archives,
                                         repo_config=config, runner=runner)
    verify_cmd = common + ['check', '-d', '-a']
    runner(verify_cmd, check=True, cwd=str(root.parent))
    query_cmd = common + ['query', '-a', '%n']
    result = runner(query_cmd, check=True, cwd=str(root.parent),
                    capture_output=True, text=True)
    registered = set(result.stdout.splitlines())
    from worker_packages import REQUIRED_PACKAGES
    missing = (REQUIRED_PACKAGES | {'5BSD-set-base'}) - registered
    if missing:
        raise ValueError('pkg database lacks required registrations: '
                         + ', '.join(sorted(missing)))
    return {'repository_update_command': update_cmd,
            'base_install_command': base_cmd, 'worker_install_command': worker_cmd,
            'dependency_check_command': verify_cmd, 'registered_packages': sorted(registered)}
