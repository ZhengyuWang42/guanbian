"""Keep test archives isolated and ignored; never clear an existing directory."""

import uuid
from pathlib import Path

import pytest


def pytest_configure(config: pytest.Config) -> None:
    if config.option.basetemp is None:
        parent = Path(__file__).resolve().parents[1] / "data" / "test-runs"
        parent.mkdir(parents=True, exist_ok=True)
        config.option.basetemp = str(parent / uuid.uuid4().hex)
