"""Import a phone / Ray-Ban Meta / Meta AI app clip into a run directory as the pipeline's video.mp4.

    uv run python -m bw.ingest <file.mp4|.mov> runs/<x> [--pack car] [--force]

Re-encodes to h264 + AAC with the rotation applied to the pixels, even dimensions and faststart (the Files API and SAM
want that). All container metadata is dropped from video.mp4, location included; only the device hint, the original
file name and the sha256 go to runs/<x>/source.json. Refuses a clip under 10 s or without a video stream.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from bw.cache import file_sha256
from bw.packs import PackError, add_pack_arg, pack_for_run, record_pack

MIN_SECONDS = 10.0
EXTENSIONS = (".mp4", ".mov", ".m4v")
VOICE_MAX_SECONDS = 600  # the Voice API takes at most 10 min of audio per request


class IngestError(ValueError):
    pass


def _probe(path) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True)
    if r.returncode:
        raise IngestError(f"{path}: ffprobe cannot read it as a video ({r.stderr.strip() or 'unknown error'})")
    return json.loads(r.stdout)


def _fraction(s):
    n, _, d = (s or "0/1").partition("/")
    return float(n) / float(d or 1) if float(d or 1) else 0.0


def _streams(info):
    video = [s for s in info["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")]
    return (video[0] if video else None), any(s["codec_type"] == "audio" for s in info["streams"])


def _duration(info, video):
    d = info.get("format", {}).get("duration") or (video or {}).get("duration")
    return float(d) if d not in (None, "N/A") else 0.0


def _device(info) -> str | None:
    """Whatever the container says about the camera: make + model tags, else None. A hint, not a verified fact."""
    tags = {}
    for t in [info.get("format", {}).get("tags", {})] + [s.get("tags", {}) for s in info["streams"]]:
        tags.update({k.lower(): str(v).strip() for k, v in t.items() if str(v).strip()})
    make = next((tags[k] for k in ("com.apple.quicktime.make", "com.android.manufacturer", "make") if k in tags), "")
    model = next((tags[k] for k in ("com.apple.quicktime.model", "com.android.model", "model") if k in tags), "")
    if model and make and not model.lower().startswith(make.lower()):
        return f"{make} {model}"
    return model or make or None


def _displayed(video):
    """(w, h) as shown: ffprobe reports the coded size and a rotation side data."""
    w, h = video["width"], video["height"]
    rot = next((sd["rotation"] for sd in video.get("side_data_list", []) if "rotation" in sd), 0)
    return (h, w) if abs(int(rot)) % 180 == 90 else (w, h)


def ingest(src, run_dir, *, pack=None, force=False) -> dict:
    """Write <run>/video.mp4 and <run>/source.json from src; returns the source.json dict."""
    src, run = Path(src), Path(run_dir)
    if not src.is_file():
        raise IngestError(f"{src}: not found")
    if src.suffix.lower() not in EXTENSIONS:
        raise IngestError(f"{src}: want {', '.join(EXTENSIONS)} (export the clip from the Meta AI app or your phone's camera roll)")
    info = _probe(src)
    video, has_audio = _streams(info)
    if video is None:
        raise IngestError(f"{src}: no video stream (is this an audio-only file?)")
    secs = _duration(info, video)
    if secs < MIN_SECONDS:
        raise IngestError(f"{src}: {secs:.1f} s is too short; a walkaround needs at least {MIN_SECONDS:.0f} s")
    pack = pack_for_run(run, pack)

    sha = file_sha256(src)
    out, meta_path = run / "video.mp4", run / "source.json"
    if out.exists() and not force:
        same = meta_path.exists() and json.loads(meta_path.read_text()).get("sha256") == sha
        if same:
            return json.loads(meta_path.read_text())
        raise IngestError(f"{out} already holds a different video; pass --force to replace it (cached SAM and Wonder results belong to the old one)")

    run.mkdir(parents=True, exist_ok=True)
    tmp = run / "video.ingest.tmp.mp4"
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-map", "0:a:0?",
           "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",  # ffmpeg applies the display-matrix rotation itself (autorotate) before this
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
           "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", "-f", "mp4", str(tmp)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            raise IngestError(f"ffmpeg failed on {src}: {r.stderr.strip()[-400:]}")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)

    got = _probe(out)
    v, audio_out = _streams(got)
    w, h = _displayed(v)
    warnings = []
    if not has_audio:
        warnings.append("no audio track: no spoken claims can be extracted from this clip")
    if has_audio and secs > VOICE_MAX_SECONDS:
        warnings.append(f"{secs:.0f} s of audio is over the Voice API limit of {VOICE_MAX_SECONDS} s: split the clip")
    meta = {"original_filename": src.name, "sha256": sha, "duration_s": round(_duration(got, v), 3),
            "fps": round(_fraction(v.get("avg_frame_rate") or v.get("r_frame_rate")), 3), "width": w, "height": h,
            "device": _device(info), "has_audio": audio_out, "pack": pack.name, "warnings": warnings}
    meta_path.write_text(json.dumps(meta, indent=2))
    record_pack(run, pack)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description="Import a phone, Ray-Ban Meta or Meta AI app clip as <run>/video.mp4 plus <run>/source.json")
    ap.add_argument("file", help=".mp4 / .mov exported from the Meta AI app or the camera roll")
    ap.add_argument("run_dir")
    add_pack_arg(ap)
    ap.add_argument("--force", action="store_true", help="replace an existing, different video.mp4")
    a = ap.parse_args(argv)
    try:
        meta = ingest(a.file, a.run_dir, pack=a.pack, force=a.force)
    except (IngestError, PackError) as e:
        raise SystemExit(f"bw.ingest: {e}")
    for w in meta["warnings"]:
        print(f"warning: {w}", file=sys.stderr)
    print(f"{Path(a.run_dir) / 'video.mp4'}: {meta['width']}x{meta['height']} {meta['fps']:g} fps {meta['duration_s']:.1f} s, "
          f"pack {meta['pack']}, device {meta['device'] or 'unknown'}")


if __name__ == "__main__":
    main()
