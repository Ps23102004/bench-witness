"""Truth-photo ground truth for Glow Check (visible yellow tracer in room light; UV_PARAMS for a UV tracer): pure code, no API call. Contract: docs/glow-contracts.md.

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
    python -m bw.uv_truth grade runs/D01                       # threshold read from docs/glow-protocol-v1.md
    python -m bw.uv_truth control cb.jpg cp.jpg --after D08     # drift check -> runs/controls/after_D08.json
The threshold is typed into docs/glow-protocol-v1.md; calibrate only suggests max(3x false_glow_mm2, MIN_THRESHOLD_MM2). Zone keys must equal
the doffing pack areas. Calibrate also stores per zone/view control median V (the glow baseline), EXIF Orientation and
exposure; grade raises on an orientation change and marks exposure_ok false when ExposureTime/ISO is >1.5x off.

Fluorescent pixel = (inside any hue band with min saturation and min value) AND (V > control median V + k), the second
term rejecting uniform skin glow. The baseline comes from the clean control, never the graded crop (a crop more than
half covered in tracer would raise its own median). Hue in degrees, S and V in 0..1. Defaults are a guess: tune on pilot.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from bw.packs import load_pack
from bw.phys.calibrate import scale_from_reference

CARD_MM = 85.6
DEFAULT_TEMPLATE = Path("protocol/uv_template.json")
DEFAULT_PROTOCOL = Path("docs/glow-protocol-v1.md")
EXPOSURE_TOL = 1.5
DEFAULT_PARAMS = {  # visible yellow tracer (mustard, or highlighter ink in hand soap) photographed in room light
    "bands": [{"hue": [40, 70], "min_s": 0.45, "min_v": 0.35}],  # pilot P2 tunes via rects.json "params"  # saturated yellow; skin sits near hue 10-35 at lower saturation
    "k_over_median": None,                                       # None: colour test only (a stain can be darker than skin)
}
MIN_THRESHOLD_MM2 = 10.0  # about a 3 x 3 mm patch: clean controls often show 0 false glow, and 0 is no threshold
UV_PARAMS = {  # if a 365 nm torch is ever used: fluorescent yellow-green / blue-white, brighter than the control skin
    "bands": [{"hue": [55, 100], "min_s": 0.35, "min_v": 0.6}, {"hue": [180, 260], "min_s": 0.08, "min_v": 0.75}],
    "k_over_median": 0.15,
}
VIEWS = {"back": "uv_back.jpg", "palm": "uv_palm.jpg"}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"truth photo missing: {path}; refusing to write a truth without it")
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


def orientation(path):
    return Image.open(path).getexif().get(0x0112, 1)


def exposure(path):
    """{exposure_time, iso} from the EXIF IFD; None per field when absent."""
    e = Image.open(path).getexif().get_ifd(0x8769)
    t, iso = e.get(0x829A), e.get(0x8827)
    iso = iso[0] if isinstance(iso, (tuple, list)) else iso
    return {"exposure_time": None if t is None else float(t), "iso": None if iso is None else float(iso)}


def exposure_ok(photos, controls):
    """False if any ExposureTime/ISO is >EXPOSURE_TOL x off its control; None if any value is missing."""
    ok, missing = True, False
    for view, e in photos.items():
        for k, v in e.items():
            c = controls.get(view, {}).get(k)
            if not v or not c:
                missing = True
                continue
            ok &= max(v / c, c / v) <= EXPOSURE_TOL
    return False if not ok else None if missing else True  # a mismatch found is never hidden by a missing value


def hsv(rgb):
    if rgb.size == 0:
        raise ValueError("empty zone rectangle")
    a = np.asarray(Image.fromarray(rgb).convert("HSV"), float) / 255
    return a[..., 0] * 360, a[..., 1], a[..., 2]


def glow_mask(rgb, params, base_v):
    """Boolean mask of tracer pixels in an HxWx3 uint8 crop. base_v: the clean control's median V for the zone."""
    h, s, v = hsv(rgb)
    band = np.zeros(h.shape, bool)
    for b in params["bands"]:
        band |= (h >= b["hue"][0]) & (h <= b["hue"][1]) & (s >= b["min_s"]) & (v >= b["min_v"])
    k = params.get("k_over_median")
    return band if k is None else band & (v > base_v + k)


def check_zones(template):
    zones, areas = set(template["back"]) | set(template["palm"]), set(load_pack("doffing").areas)
    if zones != areas:
        raise ValueError(f"rect zones must equal doffing pack areas; missing {sorted(areas - zones)}, "
                         f"extra {sorted(zones - areas)}")


def crops(img, view, template):
    if list(img.size) != list(template["image_size"]):
        raise ValueError(f"{view} photo is {img.size}, template expects {template['image_size']}")
    arr = np.asarray(img)
    for zone, (x1, y1, x2, y2) in template[view].items():
        if not (0 <= x1 < x2 <= img.size[0] and 0 <= y1 < y2 <= img.size[1]):
            raise ValueError(f"zone rect for {zone!r} in {view} is outside the image")
        yield zone, arr[y1:y2, x1:x2]


def mm_per_px(template):
    x1, _, x2, _ = template["card"]
    return scale_from_reference([x2 - x1], CARD_MM)["m_per_px"] * 1000


def zone_glow(images, template):
    """{zone: [glow_px, total_px]} summed over the photos the zone appears in. images: {view: PIL image}.
    Baseline V per view/zone comes from template['control_v_median']; raises if one is missing (no live fallback)."""
    check_zones(template)
    params = {**DEFAULT_PARAMS, **template.get("params", {})}
    base = template.get("control_v_median") or {}
    out = {}
    for view, img in images.items():
        for zone, crop in crops(img, view, template):
            if zone not in base.get(view, {}):
                raise ValueError(f"template has no control baseline V for {zone!r} in {view}; run calibrate")
            m = glow_mask(crop, params, base[view][zone])
            acc = out.setdefault(zone, [0, 0])
            acc[0] += int(m.sum())
            acc[1] += int(m.size)
    return out


def calibrate(control_back, control_palm, template_rects_json, out=DEFAULT_TEMPLATE):
    template = json.loads(Path(template_rects_json).read_text())
    check_zones(template)
    paths = {"back": control_back, "palm": control_palm}
    images = {v: load(p) for v, p in paths.items()}
    template["control_v_median"] = {v: {z: float(np.median(hsv(c)[2])) for z, c in crops(img, v, template)}
                                    for v, img in images.items()}
    template["control_orientation"] = {v: orientation(p) for v, p in paths.items()}
    template["control_exposure"] = {v: exposure(p) for v, p in paths.items()}
    glow = zone_glow(images, template)
    px_mm2 = mm_per_px(template) ** 2
    zones = {z: {"glow_frac": g / n, "glow_mm2": g * px_mm2} for z, (g, n) in glow.items()}
    false_glow = max(v["glow_mm2"] for v in zones.values())
    template.update(mm_per_px=mm_per_px(template), false_glow_mm2=false_glow, control_zones=zones,
                    suggested_threshold_mm2=max(3 * false_glow, MIN_THRESHOLD_MM2),
                    control_photos_sha256={"back": sha256(control_back), "palm": sha256(control_palm)})
    template["control_sha256"] = hashlib.sha256(
        (template["control_photos_sha256"]["back"] + template["control_photos_sha256"]["palm"]).encode()).hexdigest()
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(template, indent=2))
    print(f"false_glow_mm2={false_glow:.3f}  suggested threshold max(3x, {MIN_THRESHOLD_MM2:g}) = {max(3 * false_glow, MIN_THRESHOLD_MM2):.3f} mm2  "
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


def sealed_time(run_dir):
    """Committer time of the run's `predict: <run> ` commit touching prediction.json; None if not found."""
    run_dir = Path(run_dir)
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%cI", "--grep", f"^predict: {run_dir.name} ", "--",
                            "prediction.json"], cwd=run_dir, capture_output=True, text=True)
    except OSError:
        return None
    return datetime.fromisoformat(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None


def ordering_ok(run_dir, photos):
    """Every photo's EXIF time is after the sealing commit (protocol section 2); None if either is unknown."""
    sealed = sealed_time(run_dir)
    times = [exif_time(p) for p in photos]
    if sealed is None or any(t is None for t in times):
        return None
    return all(t > sealed for t in times)


def protocol_threshold(protocol=DEFAULT_PROTOCOL):
    """The sealed threshold from a `contaminated when glow area >= <number> mm` line; None while unfilled."""
    p = Path(protocol)
    m = p.is_file() and re.search(r"contaminated when glow area >= `?(\d+(?:\.\d+)?)`? mm", p.read_text())
    return float(m.group(1)) if m else None


def resolve_threshold(cli, protocol=DEFAULT_PROTOCOL):
    sealed = protocol_threshold(protocol)
    if sealed is not None and cli is not None and cli != sealed:
        raise ValueError(f"--threshold-mm2 {cli} differs from the sealed protocol value {sealed}")
    if sealed is None and cli is None:
        raise ValueError(f"no threshold: {protocol} has no number yet; pass --threshold-mm2")
    return sealed if sealed is not None else cli


def measure(paths, template):
    """{zone: [glow_mm2, glow_frac]} for {view: photo path}; raises if a photo's EXIF Orientation differs from control."""
    if "control_sha256" not in template:
        raise ValueError("template is not calibrated (no control_sha256); run calibrate first")
    for v, p in paths.items():
        if not Path(p).is_file():
            load(p)  # raises the missing-photo error
        want = template.get("control_orientation", {}).get(v)
        if orientation(p) != want:
            raise ValueError(f"{p}: EXIF Orientation {orientation(p)} != control {want}; rects would land on the "
                             "wrong pixels (re-shoot or recalibrate)")
    glow = zone_glow({v: load(p) for v, p in paths.items()}, template)
    px_mm2 = mm_per_px(template) ** 2
    return {z: [g * px_mm2, g / n] for z, (g, n) in glow.items()}


def control(control_back, control_palm, template, threshold_mm2, after, out_dir=Path("runs/controls")):
    """Drift check (protocol section 3): writes <out_dir>/after_DNN.json {zones: glow_mm2, pass}."""
    if not re.fullmatch(r"D\d\d|P\d", after):  # P2: the pilot's post-wash carry-over check (never read by zone_gate)
        raise ValueError(f"--after must look like D08 (or P2 in the pilot), got {after!r}")
    if not isinstance(template, dict):
        template = json.loads(Path(template).read_text())
    zones = {z: mm2 for z, (mm2, _) in measure({"back": control_back, "palm": control_palm}, template).items()}
    res = {"zones": zones, "pass": all(v < threshold_mm2 for v in zones.values()), "threshold_mm2": threshold_mm2,
           "photos_sha256": {"back": sha256(control_back), "palm": sha256(control_palm)}}
    out = Path(out_dir) / f"after_{after}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2))
    return res


def grade(run_dir, template, threshold_mm2):
    """template: dict or path to the calibrated template JSON. Raises (never writes) if a photo is missing."""
    if threshold_mm2 <= 0:
        raise ValueError("threshold_mm2 must be > 0 (type the sealed protocol value)")
    if not isinstance(template, dict):
        template = json.loads(Path(template).read_text())
    run_dir = Path(run_dir)
    paths = {v: run_dir / f for v, f in VIEWS.items()}
    zones = {z: {"glow_mm2": mm2, "glow_frac": frac, "contaminated": mm2 >= threshold_mm2}
             for z, (mm2, frac) in measure(paths, template).items()}
    exp = {v: exposure(p) for v, p in paths.items()}
    truth = {"zones": zones, "threshold": {"glow_mm2": threshold_mm2, "false_glow_mm2": template.get("false_glow_mm2")},
             "control_sha256": template["control_sha256"], "mm_per_px": mm_per_px(template),
             "photos_sha256": {v: sha256(p) for v, p in paths.items()},
             "ordering_ok": ordering_ok(run_dir, paths.values()),
             "exposure": exp, "exposure_ok": exposure_ok(exp, template.get("control_exposure", {}))}
    if truth["ordering_ok"] is None:
        print(f"WARNING: {run_dir}: ordering_ok is None (no `predict: {run_dir.name} ` commit of prediction.json, or "
              "no EXIF time); this run cannot prove the prediction was sealed before the photos", file=sys.stderr)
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
    g.add_argument("--threshold-mm2", type=float, help="default: the sealed value in --protocol")
    g.add_argument("--template", default=str(DEFAULT_TEMPLATE))
    g.add_argument("--protocol", default=str(DEFAULT_PROTOCOL))
    k = sub.add_parser("control", help="drift check on a clean-control pair")
    k.add_argument("control_back")
    k.add_argument("control_palm")
    k.add_argument("--after", required=True, help="last run before this control, e.g. D08")
    k.add_argument("--threshold-mm2", type=float)
    k.add_argument("--template", default=str(DEFAULT_TEMPLATE))
    k.add_argument("--protocol", default=str(DEFAULT_PROTOCOL))
    k.add_argument("--out-dir", default="runs/controls")
    a = ap.parse_args(argv)
    if a.cmd == "calibrate":
        if a.draw:
            d = Path(a.out).parent
            d.mkdir(parents=True, exist_ok=True)
            for view, photo in (("back", a.control_back), ("palm", a.control_palm)):
                print(draw(photo, a.rects_json, view, d / f"draw_{view}.png"))
        else:
            calibrate(a.control_back, a.control_palm, a.rects_json, a.out)
    elif a.cmd == "control":
        r = control(a.control_back, a.control_palm, a.template, resolve_threshold(a.threshold_mm2, a.protocol), a.after,
                    a.out_dir)
        print(f"control after {a.after}: {'PASS' if r['pass'] else 'FAIL (drift)'}  max {max(r['zones'].values()):.2f} mm2")
    else:
        t = grade(a.run_dir, a.template, resolve_threshold(a.threshold_mm2, a.protocol))
        for z, v in t["zones"].items():
            print(f"{z:20s} {v['glow_mm2']:8.2f} mm2  {'CONTAMINATED' if v['contaminated'] else 'clean'}")
        print("ordering_ok:", t["ordering_ok"], " exposure_ok:", t["exposure_ok"])


if __name__ == "__main__":
    sys.exit(main())
