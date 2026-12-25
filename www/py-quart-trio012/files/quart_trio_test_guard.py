import os
from pathlib import Path

import pytest


def pytest_configure(config):
    import quart_trio

    stage = Path(os.environ['QUART_TRIO_TEST_STAGE']).resolve()
    module = Path(quart_trio.__file__).resolve()
    if not module.is_relative_to(stage):
        raise pytest.UsageError(f'quart_trio loaded from {module}, outside {stage}')
