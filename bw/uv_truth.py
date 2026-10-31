"""UV-photo ground truth for Glow Check: pure code, no API call. Contract: docs/glow-contracts.md.

Hand-written rectangles file (operator writes once, pixel coords of the stand photo, [x1, y1, x2, y2]):
    {"image_size": [w, h],
     "card": [x1, y1, x2, y2],                       # the 85.6 mm card, long edge = box width
     "back": {"left back of hand": [..], "left thumb": [..], "left wrist": [..], "right back of hand": [..], ...},
     "palm": {"left palm": [..], "left thumb": [..], "left wrist": [..], "right palm": [..], ...},
     "params": {...}}                                 # optional, overrides DEFAULT_PARAMS (pilot tuning)
A zone present in both photos has its glow summed. Check placement first:
    python -m bw.uv_truth calibrate uv_back.jpg uv_palm.jpg rects.json --draw     # writes PNGs, measures nothing
Then calibrate (clean control photos), which writes protocol/uv_template.json with false_glow_mm2:
    python -m bw.uv_truth calibrate control_back.jpg control_palm.jpg rects.json
    python -m bw.uv_truth grade runs/D01 --threshold-mm2 X
The threshold is typed into docs/glow-protocol-v1.md; calibrate only suggests 3x false_glow_mm2.

Fluorescent pixel = (inside any hue band with min saturation and min value) AND (V > zone median V + k), the second
term rejecting uniform skin glow. Hue in degrees, S and V in 0..1. Defaults are a guess: tune on the pilot photos.
"""
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from bw.phys.calibrate import scale_from_reference

CARD_MM = 85.6
DEFAULT_TEMPLATE = Path("protocol/uv_template.json")
DEFAULT_PARAMS = {
    "bands": [{"hue": [55, 100], "min_s": 0.35, "min_v": 0.6},     # highlighter / Glo Germ yellow-green
              {"hue": [180, 260], "min_s": 0.08, "min_v": 0.75}],  # blue-white
    "k_over_median": 0.15,                                          # V must exceed zone median V by this
}
VIEWS = {"back": "uv_back.jpg", "palm": "uv_palm.jpg"}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"UV photo missing: {path}; refusing to write a truth without it")
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def exif_time(path):
    """DateTimeOriginal as an aware datetime (iPhone EXIF is local time, no tz -> America/New_York); None if absent."""
    exif = Image.open(path).getexif()
    raw = exif.get_ifd(0x8769).get(0x9003) or exif.get(0x0132)
    if not raw:
        return None
    try:
        return datetime.strptime(str(raw).strip(), "%Y:%m:%d %H:%M:%S").replace(tzinfo=ZoneInfo("America/New_York"))
    except ValueError:
        return None


def glow_mask(rgb, params):
    """Boolean mask of fluorescent pixels in an HxWx3 uint8 crop."""
    if rgb.size == 0:
        raise ValueError("empty zone rectangle")
    hsv = np.asarray(Image.fromarray(rgb).convert("HSV"), float) / 255
    h, s, v = hsv[..., 0] * 360, hsv[..., 1], hsv[..., 2]
    band = np.zeros(h.shape, bool)
    for b in params["bands"]:
        band |= (h >= b["hue"][0]) & (h <= b["hue"][1]) & (s >= b["min_s"]) & (v >= b["min_v"])
    return band & (v > np.median(v) + params["k_over_median"])


def mm_per_px(template):
    x1, _, x2, _ = template["card"]
    return scale_from_reference([x2 - x1], CARD_MM)["m_per_px"] * 1000


def zone_glow(images, template):
    """{zone: [glow_px, total_px]} summed over the photos the zone appears in. images: {view: PIL image}."""
    params = {**DEFAULT_PARAMS, **template.get("params", {})}
    out = {}
    for view, img in images.items():
        if list(img.size) != list(template["image_size"]):
            raise ValueError(f"{view} photo is {img.size}, template expects {template['image_size']}")
        arr = np.asarray(img)
        for zone, (x1, y1, x2, y2) in template[view].items():
            if not (0 <= x1 < x2 <= img.size[0] and 0 <= y1 < y2 <= img.size[1]):
                raise ValueError(f"zone rect for {zone!r} in {view} is outside the image")
            m = glow_mask(arr[y1:y2, x1:x2], params)
            acc = out.setdefault(zone, [0, 0])
            acc[0] += int(m.sum())
            acc[1] += int(m.size)
    return out


def calibrate(control_back, control_palm, template_rects_json, out=DEFAULT_TEMPLATE):
    template = json.loads(Path(template_rects_json).read_text())
    glow = zone_glow({"back": load(control_back), "palm": load(control_palm)}, template)
    px_mm2 = mm_per_px(template) ** 2
    zones = {z: {"glow_frac": g / n, "glow_mm2": g * px_mm2} for z, (g, n) in glow.items()}
    false_glow = max(v["glow_mm2"] for v in zones.values())
    template.update(mm_per_px=mm_per_px(template), false_glow_mm2=false_glow, control_zones=zones,
                    suggested_threshold_mm2=3 * false_glow,
                    control_photos_sha256={"back": sha256(control_back), "palm": sha256(control_palm)})
    template["control_sha256"] = hashlib.sha256(
        (template["control_photos_sha256"]["back"] + template["control_photos_sha256"]["palm"]).encode()).hexdigest()
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(template, indent=2))
    print(f"false_glow_mm2={false_glow:.3f}  suggested threshold (3x) = {3 * false_glow:.3f} mm2  "
          f"(type it into the protocol; not applied)  wrote {out}")
    return template


def draw(photo, rects_json, view, out):
    template = json.loads(Path(rects_json).read_text())
    img = load(photo)
    d = ImageDraw.Draw(img)
    for zone, r in template[view].items():
        d.rectangle(r, outline=(255, 0, 0), width=3)
        d.text((r[0] + 4, r[1] + 4), zone, fill=(255, 255, 0))
    d.rectangle(template["card"], outline=(0, 255, 255), width=3)
    img.save(out)
    return out


def ordering_ok(run_dir, photos):
    pred = Path(run_dir) / "prediction.json"
    if not pred.exists():
        return None
    created = datetime.fromisoformat(json.loads(pred.read_text())["created_utc"].replace("Z", "+00:00"))
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    times = [exif_time(p) for p in photos]
    if any(t is None for t in times):
        return None
    return all(t > created for t in times)


def grade(run_dir, template, threshold_mm2):
    """template: dict or path to the calibrated template JSON. Raises (never writes) if a photo is missing."""
    if threshold_mm2 <= 0:
        raise ValueError("threshold_mm2 must be > 0 (type the sealed protocol value)")
    if not isinstance(template, dict):
        template = json.loads(Path(template).read_text())
    if "control_sha256" not in template:
        raise ValueError("template is not calibrated (no control_sha256); run calibrate first")
    run_dir = Path(run_dir)
    paths = {v: run_dir / f for v, f in VIEWS.items()}
    images = {v: load(p) for v, p in paths.items()}
    glow = zone_glow(images, template)
    px_mm2 = mm_per_px(template) ** 2
    zones = {z: {"glow_mm2": g * px_mm2, "glow_frac": g / n, "contaminated": g * px_mm2 >= threshold_mm2}
             for z, (g, n) in glow.items()}
    truth = {"zones": zones, "threshold": {"glow_mm2": threshold_mm2, "false_glow_mm2": template.get("false_glow_mm2")},
             "control_sha256": template["control_sha256"], "mm_per_px": mm_per_px(template),
             "photos_sha256": {v: sha256(p) for v, p in paths.items()},
             "ordering_ok": ordering_ok(run_dir, paths.values())}
    (run_dir / "truth.json").write_text(json.dumps(truth, indent=2))
    return truth


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bw.uv_truth")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("control_back")
    c.add_argument("control_palm")
    c.add_argument("rects_json")
    c.add_argument("--out", default=str(DEFAULT_TEMPLATE))
    c.add_argument("--draw", action="store_true", help="only write <out dir>/draw_back.png, draw_palm.png to check rectangles")
    g = sub.add_parser("grade")
    g.add_argument("run_dir")
    g.add_argument("--threshold-mm2", type=float, required=True)
    g.add_argument("--template", default=str(DEFAULT_TEMPLATE))
    a = ap.parse_args(argv)
    if a.cmd == "calibrate":
        if a.draw:
            d = Path(a.out).parent
            d.mkdir(parents=True, exist_ok=True)
            for view, photo in (("back", a.control_back), ("palm", a.control_palm)):
                print(draw(photo, a.rects_json, view, d / f"draw_{view}.png"))
        else:
            calibrate(a.control_back, a.control_palm, a.rects_json, a.out)
    else:
        t = grade(a.run_dir, a.template, a.threshold_mm2)
        for z, v in t["zones"].items():
            print(f"{z:20s} {v['glow_mm2']:8.2f} mm2  {'CONTAMINATED' if v['contaminated'] else 'clean'}")
        print("ordering_ok:", t["ordering_ok"])


if __name__ == "__main__":
    sys.exit(main())
