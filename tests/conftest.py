import pytest


@pytest.fixture(autouse=True)
def _unsealed(monkeypatch):
    monkeypatch.setenv("BW_UNSEALED", "1")
