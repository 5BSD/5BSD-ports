"""Exercise the SDK package guard without modifying the package database."""
from pathlib import Path
import subprocess
import sys
import tempfile

checker = sys.argv[1]
with tempfile.TemporaryDirectory(prefix='esp-package-deps-') as directory:
    root = Path(directory)
    binary = root / 'owned'
    binary.write_text('test')
    link = root / 'link'
    link.symlink_to(binary)
    unknown = root / 'unowned'
    unknown.write_text('test')
    pkg = root / 'pkg'
    pkg.write_text('''#!/bin/sh
case "$1" in
  info) [ "$3" = 'good>=1' ] || exit 1; echo good-1.0 ;;
  which) [ "$3" = "$TEST_OWNED" ] || exit 1; echo owned-1.0 ;;
  query) case "$3" in good-1.0) echo devel/good ;; owned-1.0) echo devel/owned ;; *) exit 1 ;; esac ;;
  *) exit 1 ;;
esac
''')
    pkg.chmod(0o755)
    import os
    env = os.environ.copy()
    env['TEST_OWNED'] = str(binary)
    def run(*deps):
        return subprocess.run([sys.executable, checker, str(pkg), *deps], env=env,
                              capture_output=True, text=True, check=False)
    assert run('good>=1:devel/good', f'{link}:devel/owned').returncode == 0
    for dep in ('bad>=1:devel/good', 'good>=1:devel/wrong',
                f'{unknown}:devel/owned', f'{root / "absent"}:devel/owned'):
        result = run(dep)
        assert result.returncode != 0 and dep in result.stderr, dep
print('SDK package guard checks versions, ownership, origins, and symlinks')
