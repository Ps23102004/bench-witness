import pytest


@pytest.fixture(autouse=True)
def _unsealed(monkeypatch):
    monkeypatch.setenv("BW_UNSEALED", "1")


@pytest.fixture(autouse=True)
def _protocol_env(monkeypatch):
    # set-then-undo so a BW_PROTOCOL that bw.phys.run.main setdefault()s cannot leak into later tests
    monkeypatch.setenv("BW_PROTOCOL", "car")
