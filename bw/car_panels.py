"""Track the areas of a scenario pack (car body panels by default) with SAM 3.1: one concept request per noun -> {area: {frame: Box}}."""
import argparse
import json
import re
from pathlib import Path

import yaml
from meta_sam_parser import FramePrompt, PromptBox, PromptObject, build_object_prompt

from bw import sam_events as se
from bw.packs import CAR, add_pack_arg, pack_for_run
from bw.spend import SPEND_PATH, SpendLog

PASS_GAP_S = 2.0  # no panel box for longer than this ends a walkaround pass

PANELS = CAR.areas  # alias; the vocabulary lives in packs/car.yaml


def frame_size_from_wire(raw):
    """(w, h) of the first box on the wire: the displayed size, which beats ffprobe's coded size for rotated clips."""
    m = re.search(r"w=(\d+);h=(\d+)", raw)
    return (int(m[1]), int(m[2])) if m else None


def _area(b):
    return (b.right - b.left) * (b.bottom - b.top)


SIDES = ("front", "driver-side", "rear", "passenger-side")
DIRECTIONS = ("counterclockwise", "clockwise")


def load_passes(run_dir):
    """(order, direction) from <run>/passes.yaml: which side of the car each walkaround pass films, and which way you walked.

    Default: counterclockwise, front -> driver side -> rear -> passenger side (clockwise swaps the two sides).
    """
    path = Path(run_dir) / "passes.yaml"
    cfg = yaml.safe_load(path.read_text()) if path.exists() else {}
    cfg = {} if cfg is None else cfg
    direction = cfg.get("direction", DIRECTIONS[0]) if isinstance(cfg, dict) else None
    if direction not in DIRECTIONS:
        raise ValueError(f"{path}: want a mapping with direction one of {DIRECTIONS}")
    order = cfg.get("order", list(SIDES) if direction == "counterclockwise" else [SIDES[0], SIDES[3], SIDES[2], SIDES[1]])
    if not isinstance(order, list) or not order or not set(order) <= set(SIDES):
        raise ValueError(f"{path}: order must be a list drawn from {SIDES}")
    return order, direction


def _home(panel):
    """The pass side a panel is named in, or None when any pass may name it.

    ponytail: driver side = left (left-hand drive); add a passes.yaml key if a right-hand-drive car is ever filmed.
    """
    if "-left" in panel:
        return "driver-side"
    if "-right" in panel:
        return "passenger-side"
    return ("front" if panel.startswith("front") else "rear") if panel.endswith("bumper") else None


def _largest_per_frame(boxes_by_id, name, out):
    by_frame = {}
    for boxes in boxes_by_id.values():
        for b in boxes:
            by_frame.setdefault(b.frame, []).append(b)
    for f, bs in by_frame.items():
        out[name][f] = max(bs, key=_area)


def _name_by_pass(tracks, names, passes, sides, direction, naming=None):
    """{id: [Box]} -> {name: {frame: Box}}.

    naming (a pack's sam_concepts rule): "single" = one object, the largest box per frame wins; "ordinal" = names go to
    objects in the order SAM first sees them (ties: image left to right), whatever the pass; "pass_aware" = the rule below.
    None infers the car's: single when no name has a home.

    A panel that is named in one pass only (_home) is looked for in that pass only. When a pass names several panels
    (two doors on the driver side), objects are named in the order SAM first sees them over time, which the walking
    direction maps onto the car: walking counterclockwise you meet the driver side front to rear and the passenger side
    rear to front. Objects that first appear in the same frame fall back to view geometry: the camera faces the side,
    so the car's front is on the image left for the driver side and on the right for the passenger side.

    ponytail: a SAM id that changes mid-pass loses its later frames (the gate fails such runs on id swaps anyway);
    merge handoffs here if that proves too strict.
    """
    out = {n: {} for n in names}
    homes = {n: _home(n) for n in names}
    if naming is None:
        naming = "single" if all(h is None for h in homes.values()) else "pass_aware"
    if naming == "single":  # roof, hood, windshield, trunk lid: any pass, largest box wins
        _largest_per_frame(tracks, names[0], out)
        return out
    if naming == "ordinal":
        # ponytail: an id SAM changes mid-clip names the next area; fine for an unmeasured demo pack
        seen = sorted(tracks, key=lambda oid: (tracks[oid][0].frame, tracks[oid][0].left + tracks[oid][0].right))
        for name, oid in zip(names, seen):
            out[name].update({b.frame: b for b in tracks[oid]})
        return out
    for (p0, p1), side in zip(passes, sides):
        here = sorted((n for n in names if homes[n] == side), key=lambda n: not n.startswith("front"))  # front to rear
        in_pass = {oid: [b for b in boxes if p0 <= b.frame <= p1] for oid, boxes in tracks.items()}
        in_pass = {oid: boxes for oid, boxes in in_pass.items() if boxes}
        if len(here) == 1:
            _largest_per_frame(in_pass, here[0], out)
        elif here:
            front_to_rear = (side == "driver-side") == (direction == "counterclockwise")
            sign = (1 if side == "driver-side" else -1) * (1 if front_to_rear else -1)  # image x ascending = time order on ties
            seen = sorted(in_pass, key=lambda oid: (in_pass[oid][0].frame, sign * (in_pass[oid][0].left + in_pass[oid][0].right)))
            for name, oid in zip(here if front_to_rear else here[::-1], seen):
                out[name].update({b.frame: b for b in in_pass[oid]})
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


def track_panels(client, video_path, *, spend, max_workers=6, pack=CAR) -> dict[str, dict[int, "se.Box"]]:
    """One cached SAM concept request per generic noun (pack.sam_concepts; the car's are se.CAR_CONCEPTS), run max_workers at a time on one uploaded file;
    raw text saved to <run>/sam/<concept>.txt.

    Doors, wheels, fenders, quarters and bumpers are named by walkaround pass (<run>/passes.yaml, see load_passes and
    _name_by_pass). Then, per pass (see _passes over all boxes), a panel seen in an earlier pass but absent from a later one gets one
    box-prompt request (last known box, forward propagation); raw text in <run>/sam/reinit-<panel>-<pass>.txt.
    Only packs with reinit_concepts re-init; other packs name each area from its concept's objects as they are.
    """
    source = Path(video_path)
    video = se.sam_input(source)
    sam_dir = source.parent / "sam"
    sam_dir.mkdir(exist_ok=True)
    fps, probed, nframes = se.probe(video)
    sam_file = se.SamFile(client, video)
    out = {}

    def request(jobs):
        return se.segment_many(client, video, jobs, sam_file=sam_file, nframes=nframes, spend=spend, max_workers=max_workers)

    try:
        concepts = list(pack.concept_areas.items())
        raws = request([(c, f"{video} {c}", None) for c, _ in concepts])  # raises after the others finish; nothing is written
        size, tracks = None, {}
        for (concept, _), raw in zip(concepts, raws):
            (sam_dir / f"{concept}.txt").write_text(raw)
            size = size or frame_size_from_wire(raw)
            tracks[concept] = se.tracks_from_result(raw, fps)
        passes = _passes({b.frame for ts in tracks.values() for boxes in ts.values() for b in boxes}, fps)
        order, direction = load_passes(source.parent)
        sides = (order + [None] * len(passes))[:len(passes)]  # passes beyond the order name no side panels
        for concept, names in concepts:
            out.update(_name_by_pass(tracks[concept], names, passes, sides, direction, pack.sam_concepts[concept].naming))
        for panel, t in (out.items() if pack.reinit_concepts else ()):
            for i, (p0, _) in enumerate(passes):
                before = [f for f in t if f < p0]
                end = passes[i + 1][0] if i + 1 < len(passes) else float('inf')
                if _home(panel) not in (None, sides[i]):
                    continue  # a driver-side door is not looked for in the rear pass
                if not before or any(p0 <= f < end for f in t):
                    continue
                last = t[max(before)]
                box = PromptBox(int(last.left), int(last.top), int(last.right), int(last.bottom))
                prompt = build_object_prompt(size=size or probed, objects=[PromptObject(1, [FramePrompt(frame=p0, box=box)])])
                (raw,) = request([(prompt, f"{video} {panel} reinit", {"propagation_direction": "forward"})])
                (sam_dir / f"reinit-{panel}-{i}.txt").write_text(raw)
                for b in sum(se.tracks_from_result(raw, fps).values(), []):
                    if p0 <= b.frame < end:
                        t.setdefault(b.frame, b)
    finally:
        sam_file.delete()
    return out


def panel_stability(tracks, n_frames) -> dict[str, float]:
    return {p: len(t) / n_frames if n_frames > 0 else 0.0 for p, t in tracks.items()}


MULTI_OBJECT = CAR.multi_object  # door, wheel, bumper, fender, quarter panel
HANDOFF_IOU = 0.5


def _iou(a, b):
    w = min(a.right, b.right) - max(a.left, b.left)
    h = min(a.bottom, b.bottom) - max(a.top, b.top)
    inter = max(w, 0) * max(h, 0)
    return inter / (_area(a) + _area(b) - inter) if inter else 0.0


def id_swaps(raw_text_by_panel, pack=CAR) -> int:
    """Gate criterion 1. Per frame whose predecessor also has boxes, ids that vanished and ids that appeared.

    Keyed by SAM concept (the name of its sam/<concept>.txt). A single-object concept counts min(vanished, appeared).
    A multi-object concept (pack.multi_object: several doors, wheels...) counts only identity handoffs: a vanished and an
    appeared id whose boxes overlap with IoU above HANDOFF_IOU, matched one to one. One door leaving while another
    enters elsewhere is not a swap.
    """
    n = 0
    for concept, raw in raw_text_by_panel.items():
        boxes = {}
        for oid, bs in se.tracks_from_result(raw, 1).items():
            for b in bs:
                boxes.setdefault(b.frame, {})[oid] = b
        for f, cur in boxes.items():
            if f - 1 not in boxes:
                continue
            prev = boxes[f - 1]
            gone, new = [i for i in prev if i not in cur], [i for i in cur if i not in prev]
            if concept not in pack.multi_object:
                n += min(len(gone), len(new))
                continue
            pairs = sorted(((_iou(prev[g], cur[a]), g, a) for g in gone for a in new), reverse=True)
            used_g, used_a = set(), set()
            for iou, g, a in pairs:
                if iou > HANDOFF_IOU and g not in used_g and a not in used_a:
                    used_g.add(g)
                    used_a.add(a)
                    n += 1
    return n


def write_panels(path, tracks, fps, frame_size, n_frames=None):
    """<run>/panels.json; n_frames (SAM-input frame count) is the gate's criterion-1 denominator."""
    panels = {p: [[b.frame, b.t_s, b.left, b.top, b.right, b.bottom, b.confidence] for _, b in sorted(t.items())]
              for p, t in tracks.items()}
    Path(path).write_text(json.dumps({"fps": fps, "frame_size": list(frame_size) if frame_size else None, "n_frames": n_frames,
                                       "panels": panels}, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Track the pack's areas (car panels by default) with SAM 3.1 and write panels.json")
    ap.add_argument("video")
    add_pack_arg(ap)
    ap.add_argument("--spend-log", default=SPEND_PATH)
    args = ap.parse_args(argv)

    from bw.config import client as make_client
    source = Path(args.video)
    pack = pack_for_run(source.parent, args.pack)
    tracks = track_panels(make_client(), source, spend=SpendLog(args.spend_log), pack=pack)
    fps, size, nframes = se.probe(se.sam_input(source))
    for c in pack.sam_concepts:  # displayed size from the wire beats the probed size
        wire = frame_size_from_wire((source.parent / "sam" / f"{c}.txt").read_text())
        if wire:
            size = wire
            break
    write_panels(source.parent / "panels.json", tracks, fps, size, n_frames=nframes)
    print(json.dumps(panel_stability(tracks, nframes)))


if __name__ == "__main__":
    main()
