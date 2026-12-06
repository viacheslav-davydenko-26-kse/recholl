"""Shared test setup."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Every test gets its own DATA_DIR, so no test writes `./data/` in the checkout."""
    path = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(path))
    return path
