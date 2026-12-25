import os
from pathlib import Path
import pytest


def pytest_configure(config):
    import pydantic_settings
    stage = Path(os.environ['SETTINGS_TEST_STAGE']).resolve()
    module = Path(pydantic_settings.__file__).resolve()
    if not module.is_relative_to(stage):
        raise pytest.UsageError(f'pydantic_settings loaded from {module}, outside {stage}')
