"""Build a small PEP 621 wheel using the staged private setuptools."""
import os
from pathlib import Path
import sys
import tempfile
import zipfile

import setuptools
import setuptools.build_meta

assert setuptools.__version__ == sys.argv[1]
with tempfile.TemporaryDirectory(dir=sys.argv[2], prefix="pep621-") as tmp:
    project = Path(tmp)
    (project / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools"]\n'
        'build-backend = "setuptools.build_meta"\n'
        '[project]\nname = "esp-idf-port-test"\nversion = "1.2.3"\n'
        '[tool.setuptools]\npy-modules = ["esp_idf_port_test"]\n',
        encoding="utf-8",
    )
    (project / "esp_idf_port_test.py").write_text('value = 42\n', encoding="utf-8")
    (project / "dist").mkdir()
    os.chdir(project)
    wheel = project / "dist" / setuptools.build_meta.build_wheel(str(project / "dist"))
    with zipfile.ZipFile(wheel) as archive:
        assert b"value = 42" in archive.read("esp_idf_port_test.py")
        metadata = archive.read("esp_idf_port_test-1.2.3.dist-info/METADATA")
        assert b"Name: esp-idf-port-test\n" in metadata
        assert b"Version: 1.2.3\n" in metadata
