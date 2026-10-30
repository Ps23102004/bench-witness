from types import SimpleNamespace as NS

import pytest

import bw.phys.track as track
from bw.phys import run as run_mod
from bw.spend import SpendCapExceeded


def _fake_client(calls):
    def create_file(file, purpose):
        calls.append("files.create")
        return NS(id="file-1")

    def respond(**kw):
        calls.append("responses.create")
        raise AssertionError("request sent despite cap")

    return NS(files=NS(create=create_file, delete=lambda i: calls.append("files.delete")), responses=NS(create=respond))


def test_cap_usd_raises_before_any_request(tmp_path, monkeypatch):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x")
    calls = []
    monkeypatch.chdir(tmp_path)  # fresh cache dir: no cached SAM answer can hide the request
    monkeypatch.setattr(track, "sam_input", lambda p: p)
    monkeypatch.setattr(track, "probe", lambda p: (10.0, (1280, 720), 400))  # 400 frames -> $0.08 estimate
    monkeypatch.setattr(run_mod, "make_client", lambda: _fake_client(calls))
    with pytest.raises(SpendCapExceeded):
        run_mod.main([str(video), "--target", "orange ball", "--reference", "credit card", "--length-m", "0.5",
                      "--no-wonder", "--cap-usd", "0.01", "--spend-log", str(tmp_path / "spend.jsonl")])
    assert calls == []


def test_cap_usd_default_unchanged(monkeypatch, tmp_path):
    seen = {}
    real = run_mod.SpendLog

    def spy(path, **kw):
        seen.update(kw)
        return real(path, **kw)

    monkeypatch.setattr(run_mod, "SpendLog", spy)
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr(run_mod, "track_object", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("stop")))
    with pytest.raises(RuntimeError, match="stop"):
        run_mod.main([str(video), "--target", "t", "--scale-mm-per-px", "0.4", "--spend-log", str(tmp_path / "s.jsonl")])
    assert "cap_usd" not in seen
