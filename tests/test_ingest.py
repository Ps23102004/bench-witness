"""bw.ingest on synthetic clips: portrait rotation, a .mov input, too-short and video-less files. Offline; needs ffmpeg."""
import hashlib
import json
import subprocess

import pytest

from bw import ingest
from bw.ingest import IngestError


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def make_clip(path, secs=11, *, audio=True, rotation=None, tags=(), fps=30):
    """320x180 test pattern (+ sine). rotation=90 marks it portrait the way a phone does: pixels stay 320x180, a display matrix says rotate."""
    src = path.with_name("raw-" + path.name)
    inputs = ["-f", "lavfi", "-i", f"testsrc2=size=320x180:rate={fps}:duration={secs}"]
    if audio:
        inputs += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={secs}"]
    meta = [x for k, v in tags for x in ("-metadata", f"{k}={v}")]
    ffmpeg(*inputs, "-c:v", "libx264", "-pix_fmt", "yuv420p", *(["-c:a", "aac"] if audio else []), "-movflags", "use_metadata_tags", *meta, str(src))
    if rotation is None:
        src.rename(path)
    else:
        try:
            ffmpeg("-display_rotation", str(rotation), "-i", str(src), "-c", "copy", str(path))
        except subprocess.CalledProcessError:
            ffmpeg("-i", str(src), "-c", "copy", "-metadata:s:v:0", f"rotate={rotation}", str(path))
    return path


def video_stream(info):
    return next(s for s in info["streams"] if s["codec_type"] == "video")


def test_portrait_phone_clip_is_rotated_and_normalised(tmp_path):
    src = make_clip(tmp_path / "IMG_0042.mp4", rotation=90)
    assert video_stream(probe(src)).get("width") == 320  # coded landscape, display matrix says portrait
    run = tmp_path / "runs" / "c01"
    meta = ingest.ingest(src, run)

    out = probe(run / "video.mp4")
    v = video_stream(out)
    assert (v["width"], v["height"]) == (180, 320) and v["codec_name"] == "h264" and v["pix_fmt"] == "yuv420p"
    assert not any("rotation" in sd for sd in v.get("side_data_list", []))  # applied, not just flagged
    assert any(s["codec_type"] == "audio" for s in out["streams"])  # audio kept
    head = (run / "video.mp4").read_bytes()[:4096]
    assert head.index(b"moov") >= 0 and (b"mdat" not in head or head.index(b"moov") < head.index(b"mdat"))  # faststart

    saved = json.loads((run / "source.json").read_text())
    assert saved == meta
    assert saved["original_filename"] == "IMG_0042.mp4"
    assert saved["sha256"] == hashlib.sha256(src.read_bytes()).hexdigest()
    assert saved["width"] == 180 and saved["height"] == 320 and saved["fps"] == 30
    assert saved["duration_s"] == pytest.approx(11, abs=0.2) and saved["device"] is None and saved["has_audio"] is True
    assert saved["pack"] == "car" and json.loads((run / "pack.json").read_text())["name"] == "car"


def test_mov_input_with_device_metadata(tmp_path):
    src = make_clip(tmp_path / "walk.mov", tags=[("com.apple.quicktime.make", "Apple"), ("com.apple.quicktime.model", "iPhone 15 Pro"),
                                                 ("com.apple.quicktime.location.ISO6709", "+40.7128-074.0060+010.000/")])
    assert "com.apple.quicktime.model" in probe(src)["format"]["tags"]
    meta = ingest.ingest(src, tmp_path / "run")
    assert meta["device"] == "Apple iPhone 15 Pro" and meta["original_filename"] == "walk.mov"
    out = probe(tmp_path / "run" / "video.mp4")
    assert video_stream(out)["codec_name"] == "h264" and out["format"]["format_name"].startswith("mov,mp4")
    flat = json.dumps(out["format"].get("tags", {})) + (tmp_path / "run" / "source.json").read_text()
    assert "ISO6709" not in flat and "40.7128" not in flat  # location metadata is dropped, never copied on


def test_glasses_style_device_hint(tmp_path):
    src = make_clip(tmp_path / "meta.mp4", tags=[("com.android.manufacturer", "Meta"), ("com.android.model", "Ray-Ban Meta (Gen 2)")])
    assert ingest.ingest(src, tmp_path / "run")["device"] == "Meta Ray-Ban Meta (Gen 2)"


def test_clip_under_ten_seconds_is_refused(tmp_path):
    src = make_clip(tmp_path / "short.mp4", secs=5)
    with pytest.raises(IngestError, match=r"5\.0 s.*at least 10 s"):
        ingest.ingest(src, tmp_path / "run")
    assert not (tmp_path / "run" / "video.mp4").exists() and not (tmp_path / "run" / "source.json").exists()


def test_file_without_video_stream_is_refused(tmp_path):
    src = tmp_path / "voice.mp4"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=12", "-c:a", "aac", "-f", "mp4", str(src))
    with pytest.raises(IngestError, match="no video stream"):
        ingest.ingest(src, tmp_path / "run")
    assert not (tmp_path / "run" / "video.mp4").exists()


def test_unreadable_missing_and_wrong_extension(tmp_path):
    (tmp_path / "junk.mp4").write_bytes(b"not a video")
    with pytest.raises(IngestError, match="cannot read"):
        ingest.ingest(tmp_path / "junk.mp4", tmp_path / "run")
    with pytest.raises(IngestError, match="not found"):
        ingest.ingest(tmp_path / "nope.mp4", tmp_path / "run")
    avi = make_clip(tmp_path / "raw.mp4")
    avi = avi.rename(tmp_path / "clip.avi")
    with pytest.raises(IngestError, match=r"\.mp4, \.mov"):
        ingest.ingest(avi, tmp_path / "run")


def test_silent_clip_imports_with_a_warning(tmp_path):
    meta = ingest.ingest(make_clip(tmp_path / "silent.mp4", audio=False), tmp_path / "run")
    assert meta["has_audio"] is False and any("no audio" in w for w in meta["warnings"])


def test_existing_video_is_not_overwritten_unless_forced(tmp_path):
    a, b = make_clip(tmp_path / "a.mp4"), make_clip(tmp_path / "b.mp4", fps=25)
    run = tmp_path / "run"
    first = ingest.ingest(a, run)
    assert ingest.ingest(a, run) == first  # same source: nothing to do
    with pytest.raises(IngestError, match="already holds a different video.*--force"):
        ingest.ingest(b, run)
    assert json.loads((run / "source.json").read_text())["sha256"] == first["sha256"]
    assert ingest.ingest(b, run, force=True)["fps"] == 25


def test_pack_is_recorded_and_conflicts_are_caught(tmp_path):
    run = tmp_path / "run"
    meta = ingest.ingest(make_clip(tmp_path / "a.mp4"), run, pack="apartment")
    assert meta["pack"] == "apartment" and json.loads((run / "pack.json").read_text()) == {"name": "apartment", "measured": False}
    from bw.packs import PackError, pack_for_run
    assert pack_for_run(run).name == "apartment"
    with pytest.raises(PackError, match="was run with pack 'apartment'"):
        ingest.ingest(make_clip(tmp_path / "b.mp4"), run, pack="car", force=True)


def test_cli(tmp_path, capsys):
    src = make_clip(tmp_path / "x.mp4")
    ingest.main([str(src), str(tmp_path / "run"), "--pack", "apartment"])
    out = capsys.readouterr().out
    assert "video.mp4" in out and "apartment" in out
    with pytest.raises(SystemExit, match="bw.ingest: .*at least 10 s"):
        ingest.main([str(make_clip(tmp_path / "s.mp4", secs=3)), str(tmp_path / "run2")])
