#!/usr/bin/env python3
"""Check that ports shebang rewriting does not hide content changes."""
import importlib.util
from pathlib import Path
import sys
import tempfile

spec = importlib.util.spec_from_file_location('spdx_inventory', sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    sample = root / 'example.py'
    sample.write_text('#!/usr/local/bin/python3.12\n# SPDX-License-Identifier: MIT\nprint(1)\n')
    first = module.inventory(root)
    sample.write_text('#!/opt/bin/python3.13\n# SPDX-License-Identifier: MIT\nprint(1)\n')
    assert module.inventory(root) == first, 'shebang rewrite changed inventory'
    sample.write_text('#!/opt/bin/python3.13\n# SPDX-License-Identifier: MIT\nprint(2)\n')
    assert module.inventory(root) != first, 'content change was not detected'
    sample.write_text('#!/opt/bin/python3.13\n# SPDX-License-Identifier: Apache-2.0\nprint(1)\n')
    assert module.inventory(root) != first, 'marker change was not detected'
print('SPDX inventory normalization tests passed')
