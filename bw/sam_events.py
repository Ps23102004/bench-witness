"""SAM 3.1 video segmentation -> box tracks -> bench events (OVER / LIFTED / GLOVES_ON)."""
import argparse
import json
import re
import statistics
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from bw.cache import cache_key, cached, file_sha256
from bw.pricing import sam_video_cost_usd
from bw.spend import SPEND_PATH, SpendLog

MODEL = "sam-3.1"
METADATA = {"mask_encoding": "one_bit", "include_confidence": "true"}
DEFAULT_CONCEPTS = ["gloved hand", "dropper", "black cup", "red tube", "orange tube", "yellow tube",
                    "green tube", "blue bottle", "white box", "purple cup"]
# Generic nouns sent to SAM (no spatial phrases); each maps to the panel names it covers, in horizontal order.
CAR_CONCEPTS = {"bumper": ["front bumper", "rear bumper"], "hood": ["hood"], "windshield": ["windshield"], "roof": ["roof"],
                "trunk lid": ["trunk lid"], "door": ["front-left door", "front-right door", "rear-left door", "rear-right door"],
                "fender": ["front-left fender", "front-right fender"], "quarter panel": ["rear-left quarter", "rear-right quarter"],
                "wheel": ["front-left wheel", "front-right wheel", "rear-left wheel", "rear-right wheel"]}
NOT_CONTAINERS = {"dropper", "gloved hand", "blue bottle"}
MULTI_OBJECT = {"gray tube"}  # concepts that really have several objects: tracked per id; others merge ids
BAD_EVENTS = {"response.failed", "response.incomplete", "error", "response.refusal.delta", "response.refusal.done"}

SAM_FPS = 10         # SAM bills every frame ($0.0002): 30 fps x 10 concepts x 12 runs blows the $90 cap; events last seconds
SAM_WIDTH = 1280

OVER_EXPAND = 1.2    # container box scaled about its centre before the dropper-centre test
LIFT_FRAC = 0.12     # centre displacement from the median resting spot, as a fraction of frame height
GAP_S = 0.3          # frames closer than this merge into one event
MIN_S = 0.2          # shorter runs are flicker and dropped


class Box(NamedTuple):
    frame: int
    t_s: float
    left: float
    top: float
    right: float
    bottom: float
    confidence: float | None


def segment_video(client, video_path, concept, *, file_id=None, info=None, spend=None, est_usd=0.0, metadata=None) -> str:
    """Stream sam-3.1 for ONE concept; return raw_output text. Cached, so a rerun never calls the API.

    info (optional dict) is filled only on a real call: file_id, sent (request issued), frames (billed, from usage).
    spend.check(est_usd) runs only on a cache miss. A failed/incomplete/truncated stream raises, so it is never cached.
    """
    meta = {**METADATA, **(metadata or {})}  # e.g. propagation_direction for box prompts
    key = cache_key(model=MODEL, concept=concept, file=file_sha256(video_path), metadata=meta)

    def call():
        if spend is not None:
            spend.check(est_usd)
        fid = file_id() if callable(file_id) else file_id  # SamFile.get: one upload shared by concurrent requests
        if fid is None:
            with open(video_path, "rb") as f:
                fid = client.files.create(file=f, purpose="user_data").id
        if info is not None:
            info["file_id"] = fid
            info["sent"] = True
        stream = client.responses.create(
            model=MODEL, stream=True, metadata=meta,
            input=[{"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": concept},
                {"type": "input_video", "file_id": fid}]}])
        out, done = [], False
        for ev in stream:
            if ev.type == "response.output_text.delta":
                out.append(ev.delta)
            elif ev.type in BAD_EVENTS:
                raise RuntimeError(f"SAM stream for {concept!r} ended with {ev.type}")
            elif ev.type == "response.completed":
                done = True
                if info is not None:
                    usage = getattr(ev.response, "usage", None)
                    info["frames"] = getattr(usage, "video_frames_processed", None)
        if not done:
            raise RuntimeError(f"SAM stream for {concept!r} closed before response.completed")
        return "".join(out)

    return cached(key, call)


class SamFile:
    """One uploaded video shared by concurrent requests. Uploads on first use, so a fully cached run sends nothing."""

    def __init__(self, client, path):
        self.client, self.path, self.id, self._lock = client, path, None, threading.Lock()

    def get(self):
        with self._lock:
            if self.id is None:
                with open(self.path, "rb") as f:
                    self.id = self.client.files.create(file=f, purpose="user_data").id
            return self.id

    def delete(self):
        if self.id is not None:
            self.client.files.delete(self.id)


def segment_many(client, video_path, jobs, *, sam_file, nframes, spend, max_workers=6) -> list[str]:
    """Raw text per job, in job order. jobs = [(concept, spend_note, metadata | None)].

    Requests run in a thread pool and share sam_file's upload. Each does spend.check before and spend.record after,
    exactly as the serial loop did. If any raises, the rest finish (and stay cached), then the first error in job order
    is raised; a failed stream is never cached.
    """
    def one(job):
        concept, note, metadata = job
        info = {}
        try:
            return segment_video(client, video_path, concept, file_id=sam_file.get, info=info, spend=spend,
                                 est_usd=sam_video_cost_usd(nframes), metadata=metadata)
        finally:
            if info.get("sent"):  # a real request went out, even if the stream then failed
                frames = info.get("frames") or nframes
                spend.record(MODEL, {"video_frames_processed": frames}, sam_video_cost_usd(frames), note)

    if not jobs:
        return []
    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(jobs)))) as pool:
        futures = [pool.submit(one, j) for j in jobs]
    return [f.result() for f in futures]  # leaving the with-block waited for all; result() raises the first failure in order


def tracks_from_result(result, fps) -> dict[int, list[Box]]:
    """Parse SAM wire text (or any object with .raw_output) into {object_id: [Box]} by frame order.

    Boxes only; mask payloads are ignored (grammar in docs/meta-api-notes.md).
    """
    text = getattr(result, "raw_output", result)
    parts = re.split(r"<(\d+)f(?:;[^>]*)?>", text)  # ['', frame, body, frame, body, ...]
    tracks: dict[int, list[Box]] = {}
    for frame, body in zip(parts[1::2], parts[2::2]):
        frame = int(frame)
        for oid, fields in re.findall(r"(\d+)<\|box;([^|]*)\|>", body):
            kv = dict(p.split("=", 1) for p in fields.split(";") if "=" in p)
            conf = float(kv["c"]) if "c" in kv else None
            tracks.setdefault(int(oid), []).append(Box(
                frame, frame / fps, float(kv["x1"]), float(kv["y1"]), float(kv["x2"]) + 1, float(kv["y2"]) + 1, conf))  # wire corners are inclusive; store half-open
    return tracks


def _centre(b):
    return (b.left + b.right) / 2, (b.top + b.bottom) / 2


def _inside(point, b, factor):
    cx, cy = _centre(b)
    hw, hh = (b.right - b.left) * factor / 2, (b.bottom - b.top) * factor / 2
    return abs(point[0] - cx) <= hw and abs(point[1] - cy) <= hh


def _runs(hits, fps):
    """hits {frame: confidence|None} -> [(f0, f1, mean_conf)]: merge gaps <= GAP_S, drop runs < MIN_S."""
    frames = sorted(hits)
    groups, cur = [], []
    for f in frames:
        if cur and (f - cur[-1]) / fps > GAP_S:
            groups.append(cur)
            cur = []
        cur.append(f)
    if cur:
        groups.append(cur)
    out = []
    for g in groups:
        if (g[-1] - g[0]) / fps < MIN_S:
            continue
        confs = [hits[f] for f in g if hits[f] is not None]
        out.append((g[0], g[-1], round(sum(confs) / len(confs), 3) if confs else None))
    return out


def _groups(tracks_by_concept):
    """(concept, label, boxes): one group per concept (SAM ids can change when an object is handled),
    except MULTI_OBJECT concepts, which get one group per id labelled concept#id."""
    for concept, tracks in tracks_by_concept.items():
        if concept in MULTI_OBJECT:
            for oid, boxes in tracks.items():
                yield concept, f"{concept}#{oid}", boxes
        elif tracks:  # zero matches (empty SAM output) yields no group
            yield concept, concept, [b for boxes in tracks.values() for b in boxes]


def extract_events(tracks_by_concept, fps, frame_size) -> list[dict]:
    """Derive events from box geometry. frame_size = (w, h). Sorted by t_start_s."""
    events = []

    def add(runs, kind, obj, target=None, end_at_start=False):
        for f0, f1, conf in runs:
            events.append({"t_start_s": round(f0 / fps, 3), "t_end_s": round((f0 if end_at_start else f1) / fps, 3),
                           "kind": kind, "object": obj, "target": target, "confidence": conf})

    named = list(_groups(tracks_by_concept))
    containers = [n for n in named if n[0] not in NOT_CONTAINERS]
    # OVER: dropper tip (bottom-centre of its box) inside an expanded container box on the same frame
    for _, dname, dboxes in (n for n in named if n[0] == "dropper"):
        for _, cname, cboxes in containers:
            cby = {}
            for c in cboxes:
                cby.setdefault(c.frame, []).append(c)
            hits = {}
            for d in dboxes:
                for c in cby.get(d.frame, []):
                    if _inside(((d.left + d.right) / 2, d.bottom), c, OVER_EXPAND):
                        hits[d.frame] = None if d.confidence is None or c.confidence is None else (d.confidence + c.confidence) / 2
            add(_runs(hits, fps), "OVER", dname, cname)
    # LIFTED: container centre far from its median resting position (over all ids of the concept)
    min_move = LIFT_FRAC * frame_size[1]
    for _, name, boxes in containers:
        cs = [_centre(b) for b in boxes]
        rest = (statistics.median(c[0] for c in cs), statistics.median(c[1] for c in cs))  # ponytail: wrong if lifted >50% of the clip
        hits = {}
        for b, c in zip(boxes, cs):
            if ((c[0] - rest[0]) ** 2 + (c[1] - rest[1]) ** 2) ** 0.5 > min_move:
                hits[b.frame] = b.confidence
        add(_runs(hits, fps), "LIFTED", name)
    # GLOVES_ON: first surviving gloved-hand run, once per run
    hand = {}
    for _, _, boxes in (n for n in named if n[0] == "gloved hand"):
        hand.update({b.frame: b.confidence for b in boxes})
    add(_runs(hand, fps)[:1], "GLOVES_ON", "gloved hand", end_at_start=True)
    return sorted(events, key=lambda e: (e["t_start_s"], e["kind"]))


def write_events(path, events, *, fps=None, frame_size=None, concepts=None):
    Path(path).write_text(json.dumps({"fps": fps, "frame_size": list(frame_size) if frame_size else None, "concepts": list(concepts or []), "events": events}, indent=2))


def probe(video_path):
    """(fps, (w, h), total_frames) via ffprobe."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
         "stream=width,height,avg_frame_rate,r_frame_rate,nb_read_packets", "-of", "json", str(video_path)],
        capture_output=True, text=True, check=True).stdout
    s = json.loads(out)["streams"][0]
    for key in ("avg_frame_rate", "r_frame_rate"):  # avg is right for variable-rate phone video
        num, den = s[key].split("/")
        if int(den):
            break
    return int(num) / int(den), (s["width"], s["height"]), int(s.get("nb_read_packets") or 0)


def sam_input(video_path) -> Path:
    """10 fps, 1280-wide, silent, faststart copy next to the source; SAM frame k is at t = k / SAM_FPS.

    video.mp4 -> sam-input.mp4 (unchanged for old runs); any other source gets its own copy
    (video.masked.mp4 -> sam-input.video.masked.mp4), so masked and unmasked never overwrite each other."""
    src = Path(video_path)
    out = src.with_name("sam-input.mp4" if src.name == "video.mp4" else f"sam-input.{src.stem}.mp4")
    if not out.exists() or out.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-r", str(SAM_FPS), "-vf", f"scale={SAM_WIDTH}:-2",
                        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-movflags", "+faststart", str(out)],
                       check=True)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run SAM 3.1 concepts over a run video and write events.json")
    ap.add_argument("video", help="runs/rNN/video.mp4; a 10 fps sam-input.mp4 is made beside it and uploaded instead")
    ap.add_argument("--concepts", nargs="+", default=DEFAULT_CONCEPTS)
    ap.add_argument("--spend-log", default=SPEND_PATH)
    args = ap.parse_intermixed_args(argv)

    from bw.config import client as make_client
    source = Path(args.video)
    video = sam_input(source)
    sam_dir = source.parent / "sam"
    sam_dir.mkdir(exist_ok=True)
    fps, size, nframes = probe(video)
    client, spend, file_id, by_concept = make_client(), SpendLog(args.spend_log), None, {}
    try:
        for concept in args.concepts:
            info = {}
            try:
                raw = segment_video(client, video, concept, file_id=file_id, info=info, spend=spend, est_usd=sam_video_cost_usd(nframes))
            finally:
                file_id = info.get("file_id", file_id)
                if info.get("sent"):  # a real request went out, even if the stream then failed
                    frames = info.get("frames") or nframes
                    spend.record(MODEL, {"video_frames_processed": frames}, sam_video_cost_usd(frames), f"{video} {concept}")
            (sam_dir / f"{concept}.txt").write_text(raw)
            by_concept[concept] = tracks_from_result(raw, fps)
            if (m := re.search(r"w=(\d+);h=(\d+)", raw)):
                size = (int(m[1]), int(m[2]))  # displayed size beats ffprobe's coded size for rotated clips
    finally:
        if file_id is not None:
            client.files.delete(file_id)
    events = extract_events(by_concept, fps, size)
    write_events(source.parent / "events.json", events, fps=fps, frame_size=size, concepts=args.concepts)
    print(f"{len(events)} events -> {source.parent / 'events.json'}")


if __name__ == "__main__":
    main()
