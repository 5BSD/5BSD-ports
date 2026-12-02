"""Stage the complete kernel/module tree from the maintained base stage."""
import hashlib
import os
from pathlib import Path
import shutil
import stat

def _staged_root_is_allowed(source_root, *, local_workdisk='/mnt/workdisk',
                            mount_check=os.path.ismount):
    workdisk = Path(local_workdisk)
    if source_root.is_relative_to(workdisk):
        return source_root != workdisk and mount_check(workdisk)
    return source_root.is_relative_to('/usr/obj')


def copy_staged_kernel_tree(source_root, image_root, *,
                            local_workdisk='/mnt/workdisk',
                            mount_check=os.path.ismount):
    source_root = Path(source_root).resolve(strict=True)
    if not _staged_root_is_allowed(source_root,
                                   local_workdisk=local_workdisk,
                                   mount_check=mount_check):
        raise ValueError('staged source root must be under /usr/obj or the mounted local work disk')
    source = source_root / 'boot/kernel'
    source_st = source.lstat()
    if not stat.S_ISDIR(source_st.st_mode):
        raise ValueError('staged kernel directory must be a real directory')
    # Kernel packages intentionally use in-tree module aliases (for example,
    # if_ixlv.ko -> if_iavf.ko). Preserve those links, but refuse links that
    # escape the receipt-bound kernel tree or resolve to non-files.
    for path in source.rglob('*'):
        if not path.is_symlink():
            continue
        try:
            resolved = path.resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise ValueError(f'staged kernel symlink is broken or cyclic: {path}') from error
        if not resolved.is_relative_to(source) or not resolved.is_file():
            raise ValueError(f'staged kernel symlink escapes kernel tree or is not a regular file: {path}')
    kernel = source / 'kernel'
    if not stat.S_ISREG(kernel.lstat().st_mode):
        raise ValueError('staged GENERIC kernel must be a regular file, not a symlink')

    root = Path(image_root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('image root must be a real directory')
    boot = root / 'boot'
    if boot.is_symlink():
        boot.unlink()
    elif boot.exists() and not boot.is_dir():
        boot.unlink()
    boot.mkdir(exist_ok=True)
    target = boot / 'kernel'
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        target.unlink()
    elif target.exists():
        shutil.rmtree(target)
    try:
        shutil.copytree(source, target, symlinks=True, copy_function=shutil.copy2)
    except Exception:
        if target.exists():
            shutil.rmtree(target)
        raise

    digest = hashlib.sha256((target / 'kernel').read_bytes()).hexdigest()
    expected = hashlib.sha256(kernel.read_bytes()).hexdigest()
    if digest != expected:
        shutil.rmtree(target)
        raise ValueError('staged kernel copy hash mismatch')
    return {'source':str(source), 'sha256':digest,
            'files':sorted(str(p.relative_to(target)) for p in target.rglob('*') if p.is_file() and not p.is_symlink()),
            'symlinks':sorted((str(p.relative_to(target)), os.readlink(p)) for p in target.rglob('*') if p.is_symlink())}
