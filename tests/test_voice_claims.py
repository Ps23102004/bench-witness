import wave

import pytest

from bw.spend import SpendLog
from bw.voice_claims import Turn, claims_from_turns, frame_window, transcribe

TURNS = [Turn(1, "seller says the rear left door was never repainted", 4.0, 7.5),
         Turn(2, "front bumper is original and the rear-right quarter has no rust", 9.0, 13.0),
         Turn(3, "tires are brand new", 15.0, 16.5)]


class FakeHttp:
    def __init__(self, handler):
        self.handler = handler

    def post(self, url, headers=None, files=None):
        import json
        req = {"url": url, "headers": headers, "request": json.loads(files["request"][1]), "audio": files["audio"]}
        body = self.handler(req)
        return type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: body})()


def make_wav(tmp_path, seconds):
    p = tmp_path / "audio.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
        w.writeframes(b"\x00\x00" * 16000 * seconds)
    return p


def test_claims_map_single_panel():
    c = claims_from_turns(TURNS)
    assert c[0].panel == "rear-left door" and c[0].status == "mapped" and c[0].polarity == "ok"


def test_merged_turn_is_flagged_unmapped():
    assert claims_from_turns(TURNS)[1].status == "unmapped" and claims_from_turns(TURNS)[1].panel is None


def test_no_panel_term_is_unmapped():
    assert claims_from_turns(TURNS)[2].status == "unmapped"


def test_damage_polarity():
    c = claims_from_turns([Turn(1, "the hood was repainted", 0, 1)])
    assert c[0].polarity == "damage"


def test_frame_window_pads_two_seconds():
    assert frame_window(claims_from_turns(TURNS)[0], fps=10) == (20, 95)


def test_transcribe_parses_turns_and_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "k")
    posts = []
    fake = FakeHttp(lambda req: posts.append(req) or {"turns": [{"turnId": 1, "transcript": "hood is fine", "startMs": 1000, "endMs": 2500}]})
    monkeypatch.chdir(tmp_path)
    turns = transcribe(fake, make_wav(tmp_path, 3), spend=SpendLog(tmp_path / "s.jsonl"))
    assert turns == [Turn(1, "hood is fine", 1.0, 2.5)] and posts[0]["request"]["mode"] == "ENDPOINTING"
    assert posts[0]["request"]["audioEncoding"] == "WAV" and "hood" in posts[0]["request"]["keywords"]
    transcribe(fake, make_wav(tmp_path, 3), spend=SpendLog(tmp_path / "s.jsonl"))
    assert len(posts) == 1
    assert SpendLog(tmp_path / "s.jsonl").total() > 0


def test_snake_case_turns(tmp_path, monkeypatch):
    monkeypatch.setenv("MODEL_API_KEY", "k"); monkeypatch.chdir(tmp_path)
    fake = FakeHttp(lambda r: {"turns": [{"turn_id": 2, "transcript": "x", "start_ms": 500, "end_ms": 1500}]})
    assert transcribe(fake, make_wav(tmp_path, 2), spend=SpendLog(tmp_path / "s.jsonl")) == [Turn(2, "x", 0.5, 1.5)]


@pytest.mark.parametrize("text,pol", [
    ("the hood is rust-free", "ok"), ("the hood is dent free", "ok"),
    ("it has a few dents on the hood", "damage"), ("the hood has some scratches", "damage"),
    ("the hood has never been in an accident", "ok"), ("the hood doesn't have any rust", "ok"),
    ("the hood is original and the tires are scratched", "ok"),
    ("the hood is clean but the hood ornament is bent", "ok")])
def test_polarity_phrasings(text, pol):
    c = claims_from_turns([Turn(1, text, 0, 1)])[0]
    assert c.panel == "hood" and c.polarity == pol


def test_transcribe_requires_seal(tmp_path, monkeypatch):
    from bw import config
    from bw.seal import SealError
    monkeypatch.delenv("BW_UNSEALED"); monkeypatch.setenv("MODEL_API_KEY", "k"); monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "SEAL_PATH", tmp_path / "missing.sha256")
    posts = []
    fake = FakeHttp(lambda req: posts.append(req) or {"turns": []})
    with pytest.raises(SealError):
        transcribe(fake, make_wav(tmp_path, 2), spend=SpendLog(tmp_path / "s.jsonl"))
    assert not posts


def test_transcribe_rejects_over_ten_minutes(tmp_path):
    with pytest.raises(ValueError):
        transcribe(FakeHttp(lambda r: {}), make_wav(tmp_path, 601), spend=SpendLog(tmp_path / "s.jsonl"))
