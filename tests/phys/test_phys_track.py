import json
from types import SimpleNamespace as NS

import numpy as np
import pytest

import bw.phys.track as track
from bw.phys.track import TrackTooShort, track_object
from bw.spend import SpendLog
from phys_synth import wire

FPS = 10.0


class FakeClient:
    def __init__(self, wires):
        self.wires, self.calls, self.uploads, self.deleted = wires, [], 0, []
        self.files = NS(create=self._upload, delete=self.deleted.append)
        self.responses = NS(create=self._respond)

    def _upload(self, file, purpose):
        self.uploads += 1
        return NS(id="file-1")

    def _respond(self, **kw):
        concept = kw["input"][0]["content"][0]["text"]
        self.calls.append(concept)
        assert kw["input"][0]["content"][1]["file_id"] == "file-1"
        text = self.wires[concept]
        yield NS(type="response.output_text.delta", delta=text)
        yield NS(type="response.completed", response=NS(usage=NS(video_frames_processed=100)))


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    video = tmp_path / "video.mp4"
    video.write_bytes(b"fake")
    monkeypatch.setattr(track, "sam_input", lambda p: p)
    monkeypatch.setattr(track, "probe", lambda p: (FPS, (1280, 720), 100))
    return video, SpendLog(tmp_path / "spend.jsonl", cap_usd=90.0)


def ball_wire(n=60, drop=()):
    frames = {f: [(1, 100 + 5 * f, 300 + f * f * 0.1, 30, 30)] for f in range(n) if f not in drop}
    frames[0] += [(9, 50, 50, 30, 30)]  # a one-frame distractor id: the longest track must win
    return wire(frames)


def card_wire(n=60):
    return wire({f: [(4, 900, 600, 214 + (f % 3), 135)] for f in range(n)})


def test_track_object_target_and_reference(env):
    video, spend = env
    c = FakeClient({"red ball": ball_wire(), "credit card": card_wire()})
    tr = track_object(c, video, "red ball", reference_phrase="credit card", spend=spend)
    assert tr["n"] == 60 and tr["fps"] == FPS and tr["frame_size"] == [1280, 720]
    assert tr["t_s"][1] == pytest.approx(0.1)
    assert tr["cx"][0] == pytest.approx(100 + 0.0, abs=1.0) and tr["cx"][10] == pytest.approx(150, abs=1.0)
    assert np.median(tr["reference"]["width_px"]) == pytest.approx(215, abs=1)
    assert tr["target_phrase"] == "red ball" and tr["reference"]["phrase"] == "credit card"
    ref = tr["reference"]  # the per-frame card box, for --stabilize-card
    assert len(ref["t_s"]) == len(ref["cx"]) == len(ref["cy"]) == len(ref["h"]) == len(ref["width_px"]) == 60
    assert ref["t_s"][3] == pytest.approx(0.3) and ref["cx"][0] == pytest.approx(900, abs=1) and ref["cy"][0] == pytest.approx(600, abs=1)
    assert c.uploads == 1 and c.deleted == ["file-1"]  # one upload shared by both concepts, then deleted
    assert len(spend.path.read_text().splitlines()) == 2


def test_cached_rerun_makes_no_new_api_call(env):
    video, spend = env
    c = FakeClient({"red ball": ball_wire(), "credit card": card_wire()})
    first = track_object(c, video, "red ball", reference_phrase="credit card", spend=spend)
    calls, uploads, lines = list(c.calls), c.uploads, spend.path.read_text()
    second = track_object(c, video, "red ball", reference_phrase="credit card", spend=spend)
    assert c.calls == calls and c.uploads == uploads
    assert spend.path.read_text() == lines
    assert second["cx"] == first["cx"]
    json.dumps(second)


def test_short_gaps_interpolated_long_gaps_left(env):
    video, spend = env
    c = FakeClient({"red ball": ball_wire(drop={20, 21, 40, 41, 42, 43, 44, 45, 46, 47})})
    tr = track_object(c, video, "red ball", spend=spend)
    ts = np.array(tr["t_s"])
    assert 2.0 in np.round(ts, 1) and 2.1 in np.round(ts, 1)  # 2-frame gap filled
    assert 4.0 not in np.round(ts, 1)  # 8-frame gap left alone
    assert tr["n"] == len(tr["cx"]) == 60 - 8
    assert tr["reference"] is None


def test_too_few_samples_raises_clear_error(env):
    video, spend = env
    c = FakeClient({"red ball": ball_wire(n=29)})
    with pytest.raises(TrackTooShort, match="29 samples.*at least 30"):
        track_object(c, video, "red ball", spend=spend)


def test_no_detection_raises(env):
    video, spend = env
    c = FakeClient({"red ball": ""})
    with pytest.raises(TrackTooShort, match="no 'red ball'"):
        track_object(c, video, "red ball", spend=spend)
