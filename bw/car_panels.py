"""Track car body panels with SAM 3.1: one concept request per panel -> {panel: {frame: Box}}."""
import argparse
import json
import re
from pathlib import Path

from meta_sam_parser import FramePrompt, PromptBox, PromptObject, build_object_prompt

from bw import sam_events as se
from bw.pricing import sam_video_cost_usd
from bw.spend import SPEND_PATH, SpendLog

PASS_GAP_S = 2.0  # no panel box for longer than this ends a walkaround pass

PANELS = ["front bumper", "hood", "windshield", "roof", "trunk lid", "rear bumper",
          "front-left door", "front-right door", "rear-left door", "rear-right door",
          "front-left fender", "front-right fender", "rear-left quarter", "rear-right quarter",
          "front-left wheel", "front-right wheel", "rear-left wheel", "rear-right wheel"]


def frame_size_from_wire(raw):
    """(w, h) of the first box on the wire: the displayed size, which beats ffprobe's coded size for rotated clips."""
    m = re.search(r"w=(\d+);h=(\d+)", raw)
    return (int(m[1]), int(m[2])) if m else None


def _area(b):
    return (b.right - b.left) * (b.bottom - b.top)


def _name_by_order(tracks, names):
    """{id: [Box]} -> {name: {frame: Box}}: per frame keep the len(names) largest boxes, name them left to right.

    ponytail: names follow horizontal rank, not true car orientation (SAM cannot tell left from right);
    a lone visible door is named the first door. Add orientation from the walkaround direction if crops need it.
    """
    by_frame = {}
    for boxes in tracks.values():
        for b in boxes:
            by_frame.setdefault(b.frame, []).append(b)
    out = {n: {} for n in names}
    for f, bs in by_frame.items():
        keep = sorted(sorted(bs, key=_area, reverse=True)[:len(names)], key=lambda b: b.left + b.right)
        for n, b in zip(names, keep):
            out[n][f] = b
    return out


def _passes(frames, fps):
    """Frame list -> [(first, last)] split where the gap exceeds PASS_GAP_S."""
    out = []
    for f in sorted(frames):
        if out and (f - out[-1][1]) / fps <= PASS_GAP_S:
            out[-1][1] = f
        else:
            out.append([f, f])
    return out


def track_panels(client, video_path, *, spend) -> dict[str, dict[int, "se.Box"]]:
    """One cached SAM concept request per generic noun (se.CAR_CONCEPTS); raw text saved to <run>/sam/<concept>.txt.

    Then, per pass (see _passes over all panels), a panel seen in an earlier pass but absent from a later one gets one
    box-prompt request (last known box, forward propagation); raw text in <run>/sam/reinit-<panel>-<pass>.txt.
    """
    source = Path(video_path)
    video = se.sam_input(source)
    sam_dir = source.parent / "sam"
    sam_dir.mkdir(exist_ok=True)
    fps, probed, nframes = se.probe(video)
    st = {"file_id": None}
    out = {}

    def request(prompt, note, **kw):
        info = {}
        try:
            return se.segment_video(client, video, prompt, file_id=st["file_id"], info=info, spend=spend,
                                    est_usd=sam_video_cost_usd(nframes), **kw)
        finally:
            st["file_id"] = info.get("file_id", st["file_id"])
            if info.get("sent"):
                frames = info.get("frames") or nframes
                spend.record(se.MODEL, {"video_frames_processed": frames}, sam_video_cost_usd(frames), f"{video} {note}")

    try:
        size = None
        for concept, names in se.CAR_CONCEPTS.items():
            raw = request(concept, concept)
            (sam_dir / f"{concept}.txt").write_text(raw)
            size = size or frame_size_from_wire(raw)
            out.update(_name_by_order(se.tracks_from_result(raw, fps), names))
        passes = _passes({f for t in out.values() for f in t}, fps)
        for panel, t in out.items():
            for i, (p0, _) in enumerate(passes):
                before = [f for f in t if f < p0]
                end = passes[i + 1][0] if i + 1 < len(passes) else float('inf')
                if not before or any(p0 <= f < end for f in t):
                    continue
                last = t[max(before)]
                box = PromptBox(int(last.left), int(last.top), int(last.right), int(last.bottom))
                prompt = build_object_prompt(size=size or probed, objects=[PromptObject(1, [FramePrompt(frame=p0, box=box)])])
                raw = request(prompt, f"{panel} reinit", metadata={"propagation_direction": "forward"})
                (sam_dir / f"reinit-{panel}-{i}.txt").write_text(raw)
                for b in sum(se.tracks_from_result(raw, fps).values(), []):
                    if p0 <= b.frame < end:
                        t.setdefault(b.frame, b)
    finally:
        if st["file_id"] is not None:
            client.files.delete(st["file_id"])
    return out


def panel_stability(tracks, n_frames) -> dict[str, float]:
    return {p: len(t) / n_frames if n_frames > 0 else 0.0 for p, t in tracks.items()}


def id_swaps(raw_text_by_panel) -> int:
    """Per frame whose predecessor also has boxes: ids that vanished and ids that appeared count as swaps (min of the two)."""
    n = 0
    for raw in raw_text_by_panel.values():
        ids = {}
        for oid, boxes in se.tracks_from_result(raw, 1).items():
            for b in boxes:
                ids.setdefault(b.frame, set()).add(oid)
        n += sum(min(len(s - ids[f - 1]), len(ids[f - 1] - s)) for f, s in ids.items() if f - 1 in ids)
    return n


def write_panels(path, tracks, fps, frame_size, n_frames=None):
    """<run>/panels.json; n_frames (SAM-input frame count) is the gate's criterion-1 denominator."""
    panels = {p: [[b.frame, b.t_s, b.left, b.top, b.right, b.bottom, b.confidence] for _, b in sorted(t.items())]
              for p, t in tracks.items()}
    Path(path).write_text(json.dumps({"fps": fps, "frame_size": list(frame_size) if frame_size else None, "n_frames": n_frames,
                                       "panels": panels}, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Track car panels with SAM 3.1 and write panels.json")
    ap.add_argument("video")
    ap.add_argument("--spend-log", default=SPEND_PATH)
    args = ap.parse_args(argv)

    from bw.config import client as make_client
    source = Path(args.video)
    tracks = track_panels(make_client(), source, spend=SpendLog(args.spend_log))
    fps, size, nframes = se.probe(se.sam_input(source))
    for c in se.CAR_CONCEPTS:  # displayed size from the wire beats the probed size
        wire = frame_size_from_wire((source.parent / "sam" / f"{c}.txt").read_text())
        if wire:
            size = wire
            break
    write_panels(source.parent / "panels.json", tracks, fps, size, n_frames=nframes)
    print(json.dumps(panel_stability(tracks, nframes)))


if __name__ == "__main__":
    main()
