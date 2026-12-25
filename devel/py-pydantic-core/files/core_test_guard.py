import os
from pathlib import Path
import pytest


def pytest_configure(config):
    config.addinivalue_line('markers', 'thread_unsafe: not safe for thread-parallel execution')
    import pydantic_core
    stage = Path(os.environ['CORE_TEST_STAGE']).resolve()
    module = Path(pydantic_core.__file__).resolve()
    if not module.is_relative_to(stage):
        raise pytest.UsageError(f'pydantic_core loaded from {module}, outside {stage}')
