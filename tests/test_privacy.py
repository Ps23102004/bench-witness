import subprocess
from types import SimpleNamespace as NS

from PIL import Image

import pytest

from bw.car_judge import judge_car
from bw.privacy import CONCEPTS, mask_frames, mask_video
from bw.sam_events import Box


def B(l, t, r, b):
    return Box(0, 0.0, l, t, r, b, 0.9)


def solid_frame(w, h):
    return Image.new("RGB", (w, h), (200, 100, 50))


def px(img, x, y):
    return img.getpixel((x, y))


def test_mask_covers_plate_and_bystander():
    out = mask_frames(frames=[solid_frame(64, 48)], boxes={"license plate": {0: [B(0, 0, 15, 7)]}, "car": {0: [B(0, 0, 63, 47), B(40, 30, 50, 40)]}, "person": {}}, fps=10, sam_fps=10)
    assert px(out[0], 2, 2) == (0, 0, 0) and px(out[0], 45, 35) == (0, 0, 0) and px(out[0], 30, 20) != (0, 0, 0)


def test_frame_mapping_and_scaling():
    frames = [solid_frame(64, 48) for _ in range(9)]
    boxes = {"person": {1: [Box(1, 0.1, 0, 0, 16, 12, None)]}}  # SAM frame 1 = 30 fps frames 2..4
    out = mask_frames(frames, boxes, fps=30, sam_fps=10, src_wh=(32, 24))
    assert [px(f, 2, 2) == (0, 0, 0) for f in out] == [False] * 2 + [True] * 3 + [False] * 4
    assert px(out[3], 40, 30) != (0, 0, 0)  # box scaled x2 covers 0..32 x 0..24 only


def test_mask_video_end_to_end(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = tmp_path / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=orange:s=128x96:r=30:d=1", "-pix_fmt", "yuv420p", str(v)], check=True)
    wire = "".join(f"<{k}f>0<|box;x1=0;y1=0;x2=63;y2=47;w=128;h=96;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n" for k in range(10))

    class Fake:
        def __init__(self):
            self.deleted = []
            self.files = NS(create=lambda file, purpose: NS(id="f1"), delete=self.deleted.append)
            self.responses = NS(create=self._s)

        def _s(self, **kw):
            text = wire if kw["input"][0]["content"][0]["text"] == "person" else ""
            return [NS(type="response.output_text.delta", delta=text),
                    NS(type="response.completed", response=NS(usage=NS(video_frames_processed=10)))]

    fake = Fake()
    from bw.spend import SpendLog
    out = mask_video(fake, v, tmp_path / "video.masked.mp4", spend=SpendLog(tmp_path / "s.jsonl"))
    assert out.exists() and out.name.endswith(".masked.mp4") and fake.deleted == ["f1"]
    got = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    assert got[(10 * 128 + 10) * 3] < 30 and got[(80 * 128 + 100) * 3] > 150  # masked corner black, far corner orange


def test_judge_refuses_unmasked(tmp_path):
    with pytest.raises(ValueError, match="masked"):
        judge_car(None, tmp_path / "video.mp4", arm="whole_video")


def test_vin_is_a_default_concept():
    assert any("vin" in c for c in CONCEPTS)


def test_refuses_already_masked_input(tmp_path):
    with pytest.raises(ValueError, match="already masked"):
        mask_video(None, tmp_path / "video.masked.mp4", tmp_path / "o.mp4")


def test_hold_and_pad_cover_neighbour_sam_frames():
    from bw.privacy import _hold
    held = _hold({2: [B(10, 10, 20, 20)]})
    out = mask_frames([solid_frame(64, 48) for _ in range(9)], {"person": held}, fps=10, sam_fps=10)
    assert [px(f, 15, 15) == (0, 0, 0) for f in out[1:4]] == [True] * 3 and px(out[5], 15, 15) != (0, 0, 0)
    assert px(out[2], 9, 15) == (0, 0, 0)  # padded past the raw box edge


def test_spend_recorded_by_default(tmp_path, monkeypatch):
    """No spend arg still checks and records against the default SpendLog."""
    monkeypatch.chdir(tmp_path)
    import bw.privacy as pv
    calls = []

    class S:
        def check(self, *a, **k): calls.append("check")
        def record(self, *a, **k): calls.append("record")
    monkeypatch.setattr(pv, "SpendLog", S)
    v = tmp_path / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=orange:s=128x96:r=30:d=1", "-pix_fmt", "yuv420p", str(v)], check=True)
    fake = NS(files=NS(create=lambda file, purpose: NS(id="f"), delete=lambda i: None),
              responses=NS(create=lambda **kw: [NS(type="response.completed", response=NS(usage=NS(video_frames_processed=10)))]))
    mask_video(fake, v, tmp_path / "video.masked.mp4", concepts=("person",))
    assert "check" in calls and "record" in calls


def test_vfr_source_mask_follows_timestamps_not_frame_count(tmp_path, monkeypatch):
    """Phone video is often variable frame rate. Here second 1-2 is dropped, so frame counting maps the frames
    from t=2.0-2.45 s (where a white 'person' sits in the corner) onto SAM frames 15-19, which have no box: the
    person would leak. Mapping by timestamp must black out every frame that shows the person (fail closed)."""
    monkeypatch.chdir(tmp_path)
    v = tmp_path / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=orange:s=128x96:r=30:d=3",
                    "-vf", "drawbox=x=0:y=0:w=64:h=48:color=white:t=fill:enable='between(t,2,3)',select='not(between(n,30,59))'",
                    "-fps_mode", "vfr", "-pix_fmt", "yuv420p", str(v)], check=True)
    wire = "".join(f"<{k}f>0<|box;x1=0;y1=0;x2=63;y2=47;w=128;h=96;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n" for k in range(20, 30))

    class Fake:
        def __init__(self):
            self.files = NS(create=lambda file, purpose: NS(id="f1"), delete=lambda _id: None)
            self.responses = NS(create=self._s)

        def _s(self, **kw):
            text = wire if kw["input"][0]["content"][0]["text"] == "person" else ""
            return [NS(type="response.output_text.delta", delta=text),
                    NS(type="response.completed", response=NS(usage=NS(video_frames_processed=30)))]

    from bw.spend import SpendLog
    out = mask_video(Fake(), v, tmp_path / "video.masked.mp4", spend=SpendLog(tmp_path / "s.jsonl"))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(out), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    n = len(raw) // (128 * 96 * 3)
    greens = [raw[i * 128 * 96 * 3 + (10 * 128 + 10) * 3 + 1] for i in range(n)]
    assert n > 0 and max(greens) < 200  # white (G=255) never shows; orange is G=165, mask is 0
    assert min(greens) < 30  # the mask did fire


def test_refuses_unknown_frame_rate(tmp_path, monkeypatch):
    import bw.privacy as pv
    v = tmp_path / "video.mp4"
    v.write_bytes(b"x")
    monkeypatch.setattr(pv.se, "sam_input", lambda p: p)
    monkeypatch.setattr(pv.se, "probe", lambda p: (0.0, (128, 96), 0))
    with pytest.raises(ValueError, match="frame rate"):
        mask_video(None, v, tmp_path / "video.masked.mp4")
