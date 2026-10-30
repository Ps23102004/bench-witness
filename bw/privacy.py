"""Privacy masking before upload: black out the pack's privacy concepts (car: plates, bystanders, other cars) on the 30 fps frames."""
import argparse
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from bw import sam_events as se
from bw.car_panels import _area, frame_size_from_wire
from bw.packs import CAR, add_pack_arg, pack_for_run
from bw.spend import SpendLog

CONCEPTS = tuple(CAR.privacy_concepts)  # alias; the car's list lives in packs/car.yaml
PAD = 0.02  # fail closed: grow every box by this fraction of the frame on each side
HOLD = 1  # and carry it over this many neighbouring SAM frames (SAM may skip frames; the camera moves)


def mask_frame(img, n, boxes, fps, sam_fps, src_wh=None, subject="car"):
    """Fill privacy boxes black on frame n in place. boxes = {concept: {sam_frame: [Box]}} in src_wh pixels
    (default: img size). The largest `subject` box per frame (the car) stays visible."""
    sam_n = int(round(n / fps * sam_fps))
    sx, sy = (img.width / src_wh[0], img.height / src_wh[1]) if src_wh else (1, 1)
    d = ImageDraw.Draw(img)
    for concept, frames in boxes.items():
        bs = list(frames.get(sam_n, []))
        if concept == subject and bs:
            bs.remove(max(bs, key=_area))
        for b in bs:
            px, py = PAD * img.width, PAD * img.height
            d.rectangle([b.left * sx - px, b.top * sy - py, b.right * sx - 1 + px, b.bottom * sy - 1 + py], fill=(0, 0, 0))
    return img


def mask_frames(frames, boxes, fps, sam_fps=se.SAM_FPS, src_wh=None):
    return [mask_frame(f, n, boxes, fps, sam_fps, src_wh) for n, f in enumerate(frames)]


def _per_frame(tracks):
    out = {}
    for boxes in tracks.values():
        for b in boxes:
            out.setdefault(b.frame, []).append(b)
    return out


def _hold(frames, hold=HOLD):
    out = {}
    for f, bs in frames.items():
        for d in range(-hold, hold + 1):
            out.setdefault(f + d, []).extend(bs)
    return out


def mask_video(client, video_path, out_path, *, concepts=None, spend=None, max_workers=6, pack=CAR) -> Path:
    """SAM the 10 fps copy for each concept (default pack.privacy_concepts) (max_workers at a time, one upload), then black out boxes on the 30 fps frames; no audio in the output."""
    if Path(video_path).name.endswith(".masked.mp4"):
        raise ValueError(f"{video_path}: already masked; pass the original video")
    spend = spend or SpendLog()
    concepts = tuple(concepts or pack.privacy_concepts)
    fps, (w, h), _ = se.probe(video_path)
    if not fps or fps <= 0 or fps != fps:  # fail closed before any SAM call: no frame rate, no reliable mapping
        raise ValueError(f"{video_path}: unknown frame rate ({fps}); refusing to mask")
    sam_video = se.sam_input(video_path)
    sfps, (sw, sh), nframes = se.probe(sam_video)  # displayed size, rotation applied
    sam_file = se.SamFile(client, sam_video)
    try:
        raws = se.segment_many(client, sam_video, [(c, f"privacy {sam_video} {c}", None) for c in concepts],
                               sam_file=sam_file, nframes=nframes, spend=spend, max_workers=max_workers)
    finally:
        sam_file.delete()
    boxes, wire = {}, None
    for concept, raw in zip(concepts, raws):
        boxes[concept] = _per_frame(se.tracks_from_result(raw, sfps))
        wire = wire or frame_size_from_wire(raw)
    if (sw < sh) != (w < h):  # ffmpeg autorotates; ffprobe reports the coded size
        w, h = h, w
    wire = wire or (sw, sh)
    subject = pack.subject_concept
    if subject in boxes:  # the subject stays visible; other cars are held like everything else
        others = {f: sorted(bs, key=_area)[:-1] for f, bs in boxes.pop(subject).items()}
        boxes[f"other {subject}"] = others
    boxes = {c: _hold(fr) for c, fr in boxes.items()}
    w, h = w - w % 2, h - h % 2  # libx264 yuv420p needs even sizes
    # Decode at a constant rate resampled by timestamp (like sam_input's -r 10), so frame n is t = n / fps on both
    # sides; passthrough counts frames, and on variable-rate phone video the mask would drift off the plate.
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(video_path), "-vf", f"fps={fps},scale={w}:{h}",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                            "-r", str(fps), "-i", "-", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            "-movflags", "+faststart", str(out_path)], stdin=subprocess.PIPE)
    n, size = 0, w * h * 3
    try:
        while len(buf := dec.stdout.read(size)) == size:
            img = Image.frombytes("RGB", (w, h), buf)
            enc.stdin.write(mask_frame(img, n, boxes, fps, sfps, wire, subject=subject).tobytes())
            n += 1
        dec.stdout.close()
        dec.wait()
        enc.stdin.close()
        if enc.wait() or dec.returncode:
            raise RuntimeError("ffmpeg failed while masking video (see stderr above)")
    except BaseException:
        dec.kill()
        enc.kill()
        Path(out_path).unlink(missing_ok=True)
        raise
    return Path(out_path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write <run>/video.masked.mp4 with the pack's privacy concepts blacked out (car: plates, people, other cars)")
    ap.add_argument("video")
    add_pack_arg(ap)
    a = ap.parse_args(argv)
    from bw.config import client
    from bw.spend import SPEND_PATH, SpendLog
    src = Path(a.video)
    print(mask_video(client(), src, src.with_name("video.masked.mp4"), spend=SpendLog(SPEND_PATH), pack=pack_for_run(src.parent, a.pack)))


if __name__ == "__main__":
    main()
