import json

import pytest
from types import SimpleNamespace as NS

from bw import cache
from bw.sam_events import Box, extract_events, segment_video, tracks_from_result, write_events

WIRE = (
    "<0f>3<|box;x1=10;y1=20;x2=110;y2=220;w=1920;h=1080;c=0.96|><|mask;x=0;y=0;c=0.9;data=4,4,!a|b|>,"
    "7<|box;x1=300;y1=40;x2=400;y2=140;w=1920;h=1080;c=0.80|><|mask;x=0;y=0;data=4,4,!zz|>\n"
    "<1f>3<|box;x1=12;y1=22;x2=112;y2=222;w=1920;h=1080;c=0.95|>\n"
    "<5f>7<|box;x1=310;y1=50;x2=410;y2=150;w=1920;h=1080|>\n"
)


def test_parse_tracks_sparse_ids_skipped_frames():
    t = tracks_from_result(WIRE, fps=10)
    assert sorted(t) == [3, 7]
    assert [b.frame for b in t[3]] == [0, 1]
    assert [b.frame for b in t[7]] == [0, 5]  # frames 2-4 skipped
    assert t[3][1] == Box(1, 0.1, 12, 22, 113, 223, 0.95)
    assert t[7][1].confidence is None and t[7][1].t_s == 0.5
    assert t[3][0].confidence == 0.96  # mask payload with '|' did not break the box parse


def box_track(frames, cx, cy, half=20, c=0.9):
    return [Box(f, f / 10, cx(f) - half, cy(f) - half, cx(f) + half, cy(f) + half, c) for f in frames]


def test_one_over_one_lifted():
    frames = range(0, 40)
    tracks = {
        "dropper": {1: box_track(frames, lambda f: 500 if 10 <= f < 20 else 100, lambda f: 500 if 10 <= f < 20 else 100, 10)},
        "red tube": {2: box_track(frames, lambda f: 500, lambda f: 500 if f < 25 or f >= 33 else 200)},  # lifted 2.5-3.3s
        "orange tube": {3: box_track(frames, lambda f: 800, lambda f: 500)},  # never touched
        "blue bottle": {4: box_track(frames, lambda f: 500, lambda f: 500)},
    }
    ev = extract_events(tracks, fps=10, frame_size=(1920, 1080))
    assert [(e["kind"], e["object"], e["target"]) for e in ev] == [
        ("OVER", "dropper", "red tube"), ("LIFTED", "red tube", None)]
    over, lift = ev
    assert (over["t_start_s"], over["t_end_s"]) == (1.0, 1.9)
    assert (lift["t_start_s"], lift["t_end_s"]) == (2.5, 3.2)


def test_flicker_dropped_and_hand_present_once():
    hand = [Box(f, f / 10, 0, 0, 10, 10, 0.9) for f in (3, 20, 21, 22, 23)]  # f3 is a flicker
    drop = box_track([5], lambda f: 500, lambda f: 500)
    tube = box_track(range(10), lambda f: 500, lambda f: 500)
    ev = extract_events({"gloved hand": {1: hand}, "dropper": {2: drop}, "red tube": {3: tube}}, 10, (1920, 1080))
    assert [e["kind"] for e in ev] == ["GLOVES_ON"]
    assert ev[0]["t_start_s"] == ev[0]["t_end_s"] == 2.0


def test_segment_video_runs_producer_once(tmp_path, monkeypatch):
    import bw.sam_events as se
    real = cache.cached
    monkeypatch.setattr(se, "cached", lambda k, p: real(k, p, tmp_path / "cache"))
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    calls = []

    class Client:
        files = NS(create=lambda file, purpose: calls.append("upload") or NS(id="file-1"))

        class responses:
            @staticmethod
            def create(**kw):
                calls.append(kw["input"][0]["content"][0]["text"])
                assert kw["metadata"] == {"mask_encoding": "one_bit", "include_confidence": "true"}
                yield NS(type="response.output_text.delta", delta=WIRE[:20])
                yield NS(type="response.output_text.delta", delta=WIRE[20:])
                yield NS(type="response.completed", response=NS(usage=NS(video_frames_processed=60)))

    info = {}
    assert segment_video(Client, video, "red tube", info=info) == WIRE
    assert info == {"file_id": "file-1", "sent": True, "frames": 60}
    assert segment_video(Client, video, "red tube") == WIRE
    assert calls == ["upload", "red tube"]


def test_write_events(tmp_path):
    write_events(tmp_path / "e.json", [], fps=30.0, frame_size=(1920, 1080), concepts=["dropper"])
    assert json.loads((tmp_path / "e.json").read_text()) == {"fps": 30.0, "frame_size": [1920, 1080], "concepts": ["dropper"], "events": []}


def test_tall_dropper_tip_counts_as_over():
    tube = box_track(range(10), lambda f: 500, lambda f: 500)  # 40x40 centred at 500,500
    dropper = [Box(f, f / 10, 495, 380, 505, 480, 0.9) for f in range(10)]  # box centre y=430 is outside, tip y=480 inside
    ev = extract_events({"dropper": {1: dropper}, "red tube": {2: tube}}, 10, (1920, 1080))
    assert [(e["kind"], e["target"]) for e in ev] == [("OVER", "red tube")]


def test_lifted_survives_id_change():
    a = box_track(range(0, 30), lambda f: 500, lambda f: 500)
    b = box_track(range(30, 40), lambda f: 500, lambda f: 200)  # picked up, comes back under a new id
    ev = extract_events({"red tube": {1: a, 9: b}}, 10, (1920, 1080))
    assert [(e["kind"], e["object"]) for e in ev] == [("LIFTED", "red tube")]


def _client(events, calls):
    class Client:
        files = NS(create=lambda file, purpose: calls.append("upload") or NS(id="file-1"))

        class responses:
            @staticmethod
            def create(**kw):
                calls.append("create")
                yield from events
    return Client


@pytest.mark.parametrize("tail", [[NS(type="response.failed")], [NS(type="response.incomplete")], []])
def test_bad_stream_raises_and_is_not_cached(tmp_path, monkeypatch, tail):
    import bw.sam_events as se
    real = cache.cached
    monkeypatch.setattr(se, "cached", lambda k, p: real(k, p, tmp_path / "cache"))
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    client = _client([NS(type="response.output_text.delta", delta="<0f>")] + tail, [])
    with pytest.raises(RuntimeError):
        segment_video(client, video, "red tube")
    assert not (tmp_path / "cache").exists() or not list((tmp_path / "cache").iterdir())


def test_spend_check_only_on_cache_miss(tmp_path, monkeypatch):
    import bw.sam_events as se
    real = cache.cached
    monkeypatch.setattr(se, "cached", lambda k, p: real(k, p, tmp_path / "cache"))
    video = tmp_path / "v.mp4"
    video.write_bytes(b"fake")
    calls = []
    ok = [NS(type="response.output_text.delta", delta="x"), NS(type="response.completed", response=NS(usage=None))]
    spend = NS(check=lambda est: calls.append("check"))
    client = _client(ok, calls)
    segment_video(client, video, "red tube", spend=spend)
    segment_video(client, video, "red tube", spend=spend)  # cached: no check, no API
    assert calls == ["check", "upload", "create"]


def test_sam_input_keeps_masked_and_unmasked_apart(tmp_path):
    """video.mp4 keeps its old sam-input.mp4 name; the masked copy gets its own, so neither overwrites the other."""
    import subprocess
    from bw.sam_events import sam_input
    for name in ("video.mp4", "video.masked.mp4"):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=64x48:rate=30",
                        "-pix_fmt", "yuv420p", str(tmp_path / name)], check=True)
    a, b = sam_input(tmp_path / "video.mp4"), sam_input(tmp_path / "video.masked.mp4")
    assert a.name == "sam-input.mp4" and b.name == "sam-input.video.masked.mp4" and a.exists() and b.exists()
