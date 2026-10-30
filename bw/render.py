"""Overlay renderer: SAM boxes + concept labels per frame, event strip with a moving cursor."""
import argparse
import json
import re
import subprocess
import zlib
from pathlib import Path

from PIL import Image, ImageDraw

from bw.ledger import read_ledger

PALETTE = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4",
           "#46f0f0", "#f032e6", "#bcf60c", "#fabebe", "#008080", "#9a6324"]
STRIP_H = 28
_FRAME = re.compile(r"<(\d+)f(?:;[^>]*)?>")
_NUM = {"x1", "y1", "x2", "y2", "w", "h", "c"}
_BOX = re.compile(r"(\d+)<\|box;([^|]*)\|>")


def parse_boxes(text: str) -> dict[int, list[dict]]:
    """SAM wire text -> {frame: [{id, x1, y1, x2, y2, w, h, c?}]}. Ids are sparse; c is optional."""
    marks = list(_FRAME.finditer(text))
    out: dict[int, list[dict]] = {}
    for m, nxt in zip(marks, marks[1:] + [None]):
        body = text[m.end(): nxt.start() if nxt else len(text)]
        for oid, fields in _BOX.findall(body):
            box = {"id": int(oid)}
            for kv in fields.split(";"):
                k, _, v = kv.partition("=")
                if k in _NUM and v:
                    box[k] = float(v)
            if all(k in box for k in ("x1", "y1", "x2", "y2")):
                out.setdefault(int(m.group(1)), []).append(box)
    return out


def load_boxes(sam_dir) -> dict[str, dict[int, list[dict]]]:
    """Concept (file stem) -> parsed boxes, for every *.txt in sam_dir."""
    return {p.stem: parse_boxes(p.read_text()) for p in sorted(Path(sam_dir).glob("*.txt"))}


def color(concept: str) -> str:
    return PALETTE[zlib.crc32(concept.encode()) % len(PALETTE)]


def probe(video_path) -> tuple[int, int, float, float]:
    """(width, height, fps, duration_s) via ffprobe."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(video_path)],
        capture_output=True, text=True, check=True)
    j = json.loads(r.stdout)
    s = j["streams"][0]
    num, den = s["r_frame_rate"].split("/")
    return s["width"], s["height"], float(num) / float(den), float(j["format"]["duration"])


def load_events(events_path) -> list[dict]:
    data = json.loads(Path(events_path).read_text())
    return data["events"] if isinstance(data, dict) else data


def load_sam_fps(events_path, default):
    """SAM ran on a resampled copy (sam_events.SAM_FPS); events.json records that rate."""
    data = json.loads(Path(events_path).read_text())
    return (data.get("fps") if isinstance(data, dict) else None) or default


def draw_frame(img, n, fps, boxes, events, duration, src_wh, sam_fps=None):
    """Draw boxes for frame n and the event strip in place; returns img. Boxes are keyed by SAM frame index."""
    d = ImageDraw.Draw(img)
    W, H = img.size
    sam_n = n if sam_fps is None else int(round(n / fps * sam_fps))
    for concept, frames in boxes.items():
        for b in frames.get(sam_n, []):
            sx = W / b.get("w", src_wh[0])
            sy = H / b.get("h", src_wh[1])
            xy = [b["x1"] * sx, b["y1"] * sy, (b["x2"] + 1) * sx, (b["y2"] + 1) * sy]
            d.rectangle(xy, outline=color(concept), width=2)
            d.text((xy[0] + 2, xy[1] + 1), f"{concept}#{b['id']}", fill=color(concept))
    d.rectangle([0, H - STRIP_H, W, H], fill="#101010")
    for i, e in enumerate(events):
        x = e["t_start_s"] / duration * W
        d.line([x, H - STRIP_H, x, H], fill="#ffffff")
        label = f"{e.get('kind', '?')}:{e.get('object', '?')}" + (f"->{e['target']}" if e.get("target") else "")
        d.text((x + 2, H - STRIP_H + (i % 2) * 12), label, fill="#dddddd")
    cx = n / fps / duration * W if duration > 0 else 0
    d.line([cx, H - STRIP_H, cx, H], fill="#ff3030", width=2)
    return img


def render_overlay(video_path, sam_dir, events_path, out_path, *, max_seconds=None, scale=0.5):
    """Stream frames from ffmpeg, draw overlay with Pillow, pipe to an ffmpeg libx264 encode."""
    w, h, fps, dur = probe(video_path)
    if max_seconds is not None:
        dur = min(dur, max_seconds)
    sw, sh = max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)
    boxes = load_boxes(sam_dir)
    sam_fps = load_sam_fps(events_path, fps)
    events = [e for e in load_events(events_path) if e["t_start_s"] <= dur]
    t = ["-t", str(max_seconds)] if max_seconds is not None else []
    dec = subprocess.Popen(
        # resample by timestamp (as sam_input does) so frame n is t = n / fps; frame counting drifts on variable-rate video
        ["ffmpeg", "-v", "error", "-i", str(video_path), *t, "-vf", f"fps={fps},scale={sw}:{sh}",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{sw}x{sh}",
         "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-movflags", "+faststart", str(out_path)],
        stdin=subprocess.PIPE)
    n, size = 0, sw * sh * 3
    try:
        while len(buf := dec.stdout.read(size)) == size:
            img = Image.frombytes("RGB", (sw, sh), buf)
            enc.stdin.write(draw_frame(img, n, fps, boxes, events, dur, (w, h), sam_fps).tobytes())
            n += 1
        dec.stdout.close()
        dec.wait()
        enc.stdin.close()
        if enc.wait() or dec.returncode:
            raise RuntimeError("ffmpeg failed while rendering overlay (see stderr above)")
    except BaseException:
        dec.kill()
        enc.kill()
        Path(out_path).unlink(missing_ok=True)
        raise
    return Path(out_path)


def render_ledger_clip(video_path, panels_json, ledger_json, out_path, *, panel: str, t_s: float, seconds=4):
    """Hero clip: `seconds` of the (masked) video from 1 s before t_s, the panel's box drawn, the ledger row as a lower third."""
    pj = json.loads(Path(panels_json).read_text())
    rows = pj["panels"].get(panel) or []
    cands = [r for r in read_ledger(ledger_json) if r["panel"] == panel]
    row = next((r for r in cands if r.get("t_s") == t_s), cands[0] if cands else None)
    if row is None:
        raise ValueError(f"no ledger row for panel {panel!r}")
    w, h, fps, _ = probe(video_path)
    w, h = w - w % 2, h - h % 2
    fw, fh = pj.get("frame_size") or (w, h)
    sam_fps = pj.get("fps") or fps
    start = max(0.0, t_s - 1.0)
    by_frame = {r[0]: r for r in rows}
    text = f'Seller: "{row["text"]}"  |  {panel}: {row["car_shows"] or "not visible"}  |  {row["status"]}'
    dec = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", str(video_path), "-t", str(seconds), "-fps_mode", "passthrough",
         "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_path)], stdin=subprocess.PIPE)
    n, size = 0, w * h * 3
    try:
        while len(buf := dec.stdout.read(size)) == size:
            img = Image.frombytes("RGB", (w, h), buf)
            d = ImageDraw.Draw(img)
            b = by_frame.get(int(round((start + n / fps) * sam_fps)))
            if b:
                d.rectangle([b[2] * w / fw, b[3] * h / fh, b[4] * w / fw, b[5] * h / fh], outline=color(panel), width=3)
            d.rectangle([0, h * 5 // 6, w, h], fill="#101010")
            d.text((8, h * 5 // 6 + 8), text, fill="#ffffff")
            enc.stdin.write(img.tobytes())
            n += 1
        dec.stdout.close()
        dec.wait()
        enc.stdin.close()
        if enc.wait() or dec.returncode:
            raise RuntimeError("ffmpeg failed while rendering ledger clip (see stderr above)")
    except BaseException:
        dec.kill()
        enc.kill()
        Path(out_path).unlink(missing_ok=True)
        raise
    return Path(out_path)


def main():
    ap = argparse.ArgumentParser(description="Render SAM boxes + event strip over a run video.")
    ap.add_argument("run_dir")
    ap.add_argument("--out")
    ap.add_argument("--max-seconds", type=float)
    a = ap.parse_args()
    run = Path(a.run_dir)
    for name in ("video.mp4", "sam", "events.json"):
        if not (run / name).exists():
            ap.error(f"{run / name} not found")
    if a.max_seconds is not None and a.max_seconds <= 0:
        ap.error("--max-seconds must be positive")
    out = render_overlay(run / "video.mp4", run / "sam", run / "events.json",
                         a.out or run / "overlay.mp4", max_seconds=a.max_seconds)
    print(out)


if __name__ == "__main__":
    main()
