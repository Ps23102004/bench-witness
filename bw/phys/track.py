"""Pixel trajectory of a target (and the width of a reference object) from SAM 3.1 box tracks."""
import re

import numpy as np

from bw.pricing import sam_video_cost_usd
from bw.sam_events import MODEL, probe, sam_input, segment_video, tracks_from_result

MIN_SAMPLES = 30
MAX_GAP_FRAMES = 3  # interpolate gaps up to this many missing frames (0.3 s at 10 fps); longer ones stay empty


class TrackTooShort(ValueError):
    pass


def _longest(raw, fps, phrase):
    tracks = tracks_from_result(raw, fps)
    if not tracks:
        raise TrackTooShort(f"no {phrase!r} detected in the video; try a more concrete phrase or better contrast")
    return max(tracks.values(), key=len)


def _fill(boxes):
    """Boxes of one id -> (frames, cx, cy, w, h) arrays with short gaps linearly interpolated."""
    f = np.array([b.frame for b in boxes])
    cols = np.array([[(b.left + b.right) / 2, (b.top + b.bottom) / 2, b.right - b.left, b.bottom - b.top] for b in boxes])
    full = np.arange(f[0], f[-1] + 1)
    keep = np.ones(len(full), bool)
    for a, b in zip(f[:-1], f[1:]):
        if MAX_GAP_FRAMES < b - a - 1:
            keep[a - f[0] + 1: b - f[0]] = False  # long gap: no samples, rather than a made-up straight line
    full = full[keep]
    return full, *(np.interp(full, f, cols[:, i]) for i in range(4))


def _sam_call(client, spend, video, nframes, concept, state):
    info = {}
    try:
        raw = segment_video(client, video, concept, file_id=state.get("file_id"), info=info, spend=spend,
                            est_usd=sam_video_cost_usd(nframes))
    finally:
        state["file_id"] = info.get("file_id", state.get("file_id"))
        if info.get("sent") and spend is not None:  # a real request went out, even if the stream then failed
            frames = info.get("frames") or nframes
            spend.record(MODEL, {"video_frames_processed": frames}, sam_video_cost_usd(frames), f"{video} {concept}")
    return raw


def track_object(client, video_path, target_phrase, *, reference_phrase=None, spend):
    """Track the target (and optional reference) with SAM on the 10 fps copy of the video.

    One concept per request, one shared upload, cached by segment_video. Returns a JSON-able dict:
    t_s, cx, cy, w, h (pixels of the SAM frame), n, fps, frame_size, and reference {phrase, width_px, t_s, cx, cy, h} (the card box on every frame it was found) or None."""
    video = sam_input(video_path)
    fps, size, nframes = probe(video)
    state = {}
    try:
        raw_t = _sam_call(client, spend, video, nframes, target_phrase, state)
        raw_r = _sam_call(client, spend, video, nframes, reference_phrase, state) if reference_phrase else None
    finally:
        if state.get("file_id") is not None:
            client.files.delete(state["file_id"])
    frames, cx, cy, w, h = _fill(_longest(raw_t, fps, target_phrase))
    if len(frames) < MIN_SAMPLES:
        raise TrackTooShort(f"only {len(frames)} samples for {target_phrase!r}; need at least {MIN_SAMPLES} "
                            "(keep the object in frame longer, add contrast, or retake)")
    if (m := re.search(r"w=(\d+);h=(\d+)", raw_t)):
        size = (int(m[1]), int(m[2]))  # displayed size beats ffprobe's coded size for rotated clips
    ref = None
    if raw_r is not None:
        boxes = _longest(raw_r, fps, reference_phrase)  # raw, unfilled: dropouts must stay visible to --stabilize-card
        ref = {"phrase": reference_phrase, "width_px": [b.right - b.left for b in boxes], "t_s": [b.frame / fps for b in boxes],
               "cx": [(b.left + b.right) / 2 for b in boxes], "cy": [(b.top + b.bottom) / 2 for b in boxes],
               "h": [b.bottom - b.top for b in boxes]}
    return {"target_phrase": target_phrase, "fps": fps, "frame_size": list(size), "n": len(frames),
            "t_s": (frames / fps).tolist(), "cx": cx.tolist(), "cy": cy.tolist(), "w": w.tolist(), "h": h.tolist(),
            "reference": ref}
