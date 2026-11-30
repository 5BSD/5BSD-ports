"""Copy the staged 5BSD base payload used by a disposable worker image."""
from pathlib import Path
import shutil


STAGED_BASE_DIRECTORIES = (
    'bin', 'sbin', 'usr/bin', 'usr/sbin', 'usr/lib', 'usr/libexec',
    'lib', 'libexec',
)


def copy_staged_base(source_root, image_root, copy_function):
    """Copy runtime trees only from the provenance-verified base stage.

    Keep symlinks as symlinks. In particular, never resolve ELF dependencies
    with the host's ldd and copy whatever libraries happen to satisfy them.
    """
    source_root = Path(source_root)
    image_root = Path(image_root)
    for directory in STAGED_BASE_DIRECTORIES:
        shutil.copytree(source_root / directory, image_root / directory,
                        symlinks=True, dirs_exist_ok=True,
                        copy_function=copy_function)
