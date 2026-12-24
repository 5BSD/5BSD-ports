"""Register the sequential-test marker and verify the staged package."""

import os
from pathlib import Path

import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "thread_unsafe: tests not safe for thread-parallel execution"
    )
    import pydantic

    stage = Path(os.environ["PYDANTIC_TEST_STAGE"]).resolve()
    module = Path(pydantic.__file__).resolve()
    if not module.is_relative_to(stage):
        raise pytest.UsageError(f"Pydantic loaded from {module}, outside {stage}")
