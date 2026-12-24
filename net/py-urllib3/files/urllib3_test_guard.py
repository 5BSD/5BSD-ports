import os
from pathlib import Path
import pytest


def pytest_configure(config):
    import urllib3
    stage = Path(os.environ['URLLIB3_TEST_STAGE']).resolve()
    module = Path(urllib3.__file__).resolve()
    if not module.is_relative_to(stage):
        raise pytest.UsageError(f'urllib3 loaded from {module}, outside {stage}')
