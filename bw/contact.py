"""Glove-to-skin contact windows from the raw glove and hand SAM tracks of a run (contract: docs/glow-contracts.md)."""
import argparse
import json
from pathlib import Path

from bw import sam_events as se
from bw.car_panels import frame_size_from_wire
from bw.packs import add_pack_arg, pack_for_run
from bw.render import parse_boxes

GAP_PX = 12      # max glove-to-skin distance in wire-size px
OWN_COVER = 0.8  # a hand box holding this share of a glove box's area is a gloved hand, not skin
MIN_RUN, MERGE_GAP, PAD = 2, 2, 5  # frames: shortest window, gaps merged, +/- padding (0.5 s at 10 fps)


def _cover(h, g):
    """Share of glove box g's area inside hand box h (containment, not IoU: a hand box may be much larger than its glove)."""
    w = min(h["x2"], g["x2"]) - max(h["x1"], g["x1"])
    ht = min(h["y2"], g["y2"]) - max(h["y1"], g["y1"])
    a = (g["x2"] - g["x1"]) * (g["y2"] - g["y1"])
    return max(0, w) * max(0, ht) / a if a > 0 else 0.0


def _gap(a, b):
    """Edge-to-edge distance in px; 0 when the boxes overlap."""
    return max(0, max(a["x1"], b["x1"]) - min(a["x2"], b["x2"]), max(a["y1"], b["y1"]) - min(a["y2"], b["y2"]))


def _union(*bs):
    return [min(b["x1"] for b in bs), min(b["y1"] for b in bs), max(b["x2"] for b in bs), max(b["y2"] for b in bs)]


def contact_frames(gloves, hands, gap_px=GAP_PX) -> dict[int, list[float]]:
    """{frame: union box} of frames where a glove touches (or is within gap_px of) bare skin."""
    out = {}
    for f, gs in gloves.items():
        pairs = [(g, h) for h in hands.get(f, []) if all(_cover(h, g2) < OWN_COVER for g2 in gs) for g in gs if _gap(g, h) <= gap_px]
        if pairs:
            out[f] = _union(*[b for p in pairs for b in p])
    return out


def windows_from(cf, last_frame):
    """[(start, end)] padded windows from contact frames: runs >= MIN_RUN, merged over gaps <= MERGE_GAP."""
    runs, fs = [], sorted(cf)
    for f in fs:
        if runs and f == runs[-1][1] + 1:
            runs[-1][1] = f
        else:
            runs.append([f, f])
    runs = [r for r in runs if r[1] - r[0] + 1 >= MIN_RUN]
    merged = []
    for s, e in runs:
        if merged and s - merged[-1][1] - 1 <= MERGE_GAP:
            merged[-1][1] = e
        else:
            merged.append([s, e])
    padded = []
    for s, e in merged:
        s, e = max(0, s - PAD), min(last_frame, e + PAD)
        if padded and s <= padded[-1][1] + 1:
            padded[-1][1] = e
        else:
            padded.append([s, e])
    return padded


def compute_contact(gloves, hands, fps, frame_size, gap_px=GAP_PX) -> dict:
    cf = contact_frames(gloves, hands, gap_px)
    wins = windows_from(cf, max([*gloves, *hands], default=0))
    wl, rows = [], []
    for s, e in wins:
        own = sorted(f for f in cf if s <= f <= e)  # contact frames inside; padding borrows the nearest one's box
        for f in range(s, e + 1):
            b = cf.get(f) or cf[min(own, key=lambda c: abs(c - f))]
            rows.append([f, round(f / fps, 3), *b])
        wb = [r[2:6] for r in rows[-(e - s + 1):]]
        wl.append({"start_f": s, "end_f": e, "box": [min(b[0] for b in wb), min(b[1] for b in wb), max(b[2] for b in wb), max(b[3] for b in wb)]})
    return {"fps": fps, "frame_size": list(frame_size) if frame_size else None, "windows": wl, "rows": rows}


def write_contact(run_dir, pack=None, gap_px=GAP_PX) -> dict:
    run = Path(run_dir)
    pack = pack or pack_for_run(run)
    g_c, h_c = pack.track_concepts
    wires = {c: (run / "sam" / f"{c}.txt").read_text() for c in (g_c, h_c)}
    size = next((s for s in map(frame_size_from_wire, wires.values()) if s), None)
    res = compute_contact(parse_boxes(wires[g_c]), parse_boxes(wires[h_c]), se.SAM_FPS, size, gap_px)
    (run / "contact.json").write_text(json.dumps(res, indent=2))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description="Write <run>/contact.json from the glove and hand SAM tracks.")
    ap.add_argument("run_dir")
    add_pack_arg(ap)
    ap.add_argument("--gap-px", type=float, default=GAP_PX)
    a = ap.parse_args(argv)
    r = write_contact(a.run_dir, pack_for_run(a.run_dir, a.pack), a.gap_px)
    print(f"{len(r['windows'])} contact window(s), {len(r['rows'])} frame(s)")


if __name__ == "__main__":
    main()
