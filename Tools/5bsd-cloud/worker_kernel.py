"""Stage the complete kernel/module tree from the maintained base stage."""
import hashlib
import os
from pathlib import Path
import shutil
import stat

def copy_staged_kernel_tree(source_root, image_root):
    source_root = Path(source_root).resolve(strict=True)
    if not source_root.is_relative_to('/usr/obj'):
        raise ValueError('staged source root must be under /usr/obj')
    source = source_root / 'boot/kernel'
    source_st = source.lstat()
    if not stat.S_ISDIR(source_st.st_mode):
        raise ValueError('staged kernel directory must be a real directory')
    if any(path.is_symlink() for path in source.rglob('*')):
        raise ValueError('staged kernel tree must not contain symlinks')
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
        shutil.copytree(source, target, symlinks=False, copy_function=shutil.copy2)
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
            'files':sorted(str(p.relative_to(target)) for p in target.rglob('*') if p.is_file() and not p.is_symlink())}
