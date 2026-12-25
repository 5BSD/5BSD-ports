import os
from pathlib import Path

import pytest


def pytest_configure(config):
    import quart

    stage = Path(os.environ['QUART_TEST_STAGE']).resolve()
    module = Path(quart.__file__).resolve()
    if not module.is_relative_to(stage):
        raise pytest.UsageError(f'quart loaded from {module}, outside {stage}')
