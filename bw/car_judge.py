"""Panel judge: Muse Wonder rates each area of a scenario pack (car panels by default) from video, SAM crops, voice-selected frames or uniform frames."""
import argparse
import base64
import io
import json
import logging
import random
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from bw import sam_events as se
from bw.cache import cache_key, cached, file_sha256
from bw.cost import CACHE_HINTS
from bw.packs import CAR, add_pack_arg, pack_for_run
from bw.pricing import PRICES, cost_from_usage
from bw.spend import SpendLog
from bw.voice_claims import frame_window

log = logging.getLogger(__name__)
CAR_ARMS = ["whole_video", "sam_crops", "voice_frames", "uniform_frames"]  # the pre-registered car arms (run_car default)
GLOW_ARMS = ["contact_crops", "shuffled_frames"]  # one request for all zones (doffing pack, docs/glow-protocol-v1.md)
ARMS = CAR_ARMS + GLOW_ARMS
CONDITIONS = CAR.conditions  # alias of the car pack (packs/car.yaml)
DEFAULT_ESTIMATE_USD = 1.0
MAX_OUTPUT_TOKENS = 4000
EXPAND = 1.15
JPEG_QUALITY = 85

def make_schema(pack) -> dict:
    return {
        "type": "object", "additionalProperties": False, "required": ["findings"],
        "properties": {"findings": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["panel", "condition", "confidence", "t_s", "evidence"],
            "properties": {
                "panel": {"type": "string", "enum": pack.areas},
                "condition": {"type": "string", "enum": pack.conditions},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                "t_s": {"type": ["number", "null"]},
                "evidence": {"type": "string"},
            }}}},
    }


CAR_SCHEMA = make_schema(CAR)
INSTRUCTIONS = CAR.instructions


def _schema_name(pack):
    return "".join(w.capitalize() for w in pack.name.split("_")) + "Findings"  # car -> CarFindings


def parse_findings(text, pack=CAR) -> list[dict]:
    """Findings from Wonder's JSON; panels outside the vocabulary are dropped and logged, not scored."""
    out = []
    for f in json.loads(text)["findings"]:
        if f["panel"] in pack.areas:
            out.append(f)
        else:
            log.warning("dropped finding for unknown panel %r", f["panel"])
    return out


def _spread(items, n):
    """Up to n items spread evenly over the list (first and last included)."""
    if len(items) <= n:
        return list(items)
    return [items[round(i * (len(items) - 1) / (n - 1))] for i in range(n)] if n > 1 else [items[0]]


def grab_frame(video, t_s) -> Image.Image:
    png = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t_s:.3f}", "-i", str(video), "-frames:v", "1",
                          "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
    return Image.open(io.BytesIO(png)).convert("RGB")


def _data_url(img):
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=JPEG_QUALITY)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def _crop(img, row, frame_size):
    """Crop to the SAM box (wire-size coordinates scaled by W/w) expanded by EXPAND."""
    sx = img.width / frame_size[0] if frame_size else 1.0
    sy = img.height / frame_size[1] if frame_size else 1.0
    l, t, r, b = row[2] * sx, row[3] * sy, row[4] * sx, row[5] * sy
    cx, cy, hw, hh = (l + r) / 2, (t + b) / 2, (r - l) * EXPAND / 2, (b - t) * EXPAND / 2
    return img.crop((max(0, int(cx - hw)), max(0, int(cy - hh)), min(img.width, int(cx + hw) + 1), min(img.height, int(cy + hh) + 1)))


def _estimate(spend, model):
    """Largest recorded cost for this model, else DEFAULT_ESTIMATE_USD."""
    costs = [json.loads(l)["cost_usd"] for l in spend.path.read_text().splitlines()
             if l.strip() and json.loads(l).get("model") == model] if spend.path.exists() else []
    return max(costs, default=DEFAULT_ESTIMATE_USD)


def _load(panels, claims, run_dir):
    if panels is None:
        panels = json.loads((run_dir / "panels.json").read_text())
    if claims is None and (run_dir / "claims.json").exists():
        claims = json.loads((run_dir / "claims.json").read_text())
    rows = panels.get("panels", panels)
    return rows, panels.get("fps") or se.SAM_FPS, panels.get("frame_size"), claims or []


def _ask(client, spend, model, effort, arm, video_path, vhash, key_parts, make_content, pack=CAR):
    """One cached structured Wonder request; make_content() is a context manager yielding the input, entered only on a cache miss."""
    schema = make_schema(pack)
    key = cache_key(kind="car_judge", model=model, arm=arm, effort=effort, schema=schema,
                    max_output_tokens=MAX_OUTPUT_TOKENS, file=vhash, **key_parts)

    def produce():
        spend.check(_estimate(spend, model))
        with make_content() as content:
            resp = client.responses.create(
                model=model, reasoning={"effort": effort}, max_output_tokens=MAX_OUTPUT_TOKENS,
                text={"format": {"type": "json_schema", "name": _schema_name(pack), "schema": schema}},
                input=[{"type": "message", "role": "user", "content": content}], **CACHE_HINTS)
        spend.record(model, resp.usage, cost_from_usage(model, resp.usage), f"judge {arm} {video_path}")
        json.loads(resp.output_text)  # truncated JSON must not enter the cache
        return resp.output_text

    return parse_findings(cached(key, produce), pack)


@contextmanager
def _uploaded(client, video_path, instructions=INSTRUCTIONS):
    """Whole-video content: upload, yield, always delete."""
    with open(video_path, "rb") as f:
        up = client.files.create(file=f, purpose="user_data")
    try:
        yield [{"type": "input_text", "text": f"{instructions}\n\nReport every panel in the vocabulary."},
               {"type": "input_file", "file_id": up.id}]
    finally:
        try:
            client.files.delete(up.id)
        except Exception as e:  # a failed delete must not hide the real error
            print(f"warning: could not delete {up.id}: {e}", file=sys.stderr)


def _frame_request(client, spend, model, effort, arm, video_path, vhash, panel, frames, fps, frame_size, crop_rows, run, pack=CAR):
    """One request per panel: a label plus an image per sampled frame, grabbed from the masked video itself."""
    def content():
        c = [{"type": "input_text", "text": f"{pack.instructions}\n\nReport ONLY the panel: {panel}. The images are frames from the walkaround, "
                                            f"each labelled with its frame number and time."}]
        for f in frames:
            img = grab_frame(video_path, f / fps)
            if crop_rows:
                img = _crop(img, crop_rows[f], frame_size)
            c += [{"type": "input_text", "text": f"frame {f} t={f / fps:.2f}s"}, {"type": "input_image", "image_url": _data_url(img)}]
        return nullcontext(c)

    # boxes, frame_size, EXPAND and JPEG_QUALITY decide the pixels sent; the masked-video hash covers the source frames
    parts = dict(panel=panel, frames=list(frames), run=run, prompt=pack.instructions, frame_size=frame_size, expand=EXPAND, quality=JPEG_QUALITY,
                 boxes=[crop_rows[f][2:6] for f in frames] if crop_rows else None)
    found = _ask(client, spend, model, effort, arm, video_path, vhash, parts, content, pack)
    stray = [f for f in found if f["panel"] != panel]
    if stray:
        log.warning("dropped %d finding(s) outside requested panel %r", len(stray), panel)
    return [f for f in found if f["panel"] == panel]


def _zones_request(client, spend, model, effort, arm, video_path, vhash, frames, labels, fps, frame_size, boxes, run, pack, seed=None):
    """ONE request for every zone; frames in the given order, each with its label. Zones Wonder skips -> unverifiable, confidence 0."""
    def content():
        c = [{"type": "input_text", "text": f"{pack.instructions}\n\nReport one finding for EVERY zone. The images are frames from the {pack.subject_noun}."}]
        for f, lab, box in zip(frames, labels, boxes):
            img = grab_frame(video_path, f / fps)
            if box:
                img = _crop(img, box, frame_size)
            c += [{"type": "input_text", "text": lab}, {"type": "input_image", "image_url": _data_url(img)}]
        return nullcontext(c)

    parts = dict(frames=list(frames), labels=labels, run=run, prompt=pack.instructions, frame_size=frame_size, expand=EXPAND, quality=JPEG_QUALITY,
                 boxes=[b[2:6] if b else None for b in boxes], seed=seed)
    found = _ask(client, spend, model, effort, arm, video_path, vhash, parts, content, pack)  # all kept: zone_gate.predicted resolves conflicts
    seen = {f["panel"] for f in found}
    return found + [{"panel": a, "condition": "unverifiable", "confidence": 0, "t_s": None, "evidence": "no finding returned"}
                    for a in pack.areas if a not in seen]


def judge_car(client, video_path, *, arm, panels=None, claims=None, frames_per_panel=12, model="muse-wonder-1.0",
              effort="medium", spend=None, run_dir=None, run=1, allow_unmasked=False, pack=CAR) -> dict:
    """Findings {"findings": [...]} for one arm; saved to <run>/findings.<arm>.json. Refuses unmasked video."""
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}; known: {ARMS}")
    video_path = Path(video_path)
    if not allow_unmasked and not video_path.name.endswith(".masked.mp4"):
        raise ValueError(f"{video_path}: judge needs the privacy-masked video (*.masked.mp4)")
    if model not in PRICES:
        raise ValueError(f"unpriced model {model!r}; known: {sorted(PRICES)}")
    spend = spend or SpendLog()
    out_dir = Path(run_dir) if run_dir is not None else video_path.parent
    findings, vhash = [], file_sha256(video_path)
    if arm == "whole_video":
        findings = _ask(client, spend, model, effort, arm, video_path, vhash, dict(run=run, prompt=pack.instructions),
                        lambda: _uploaded(client, video_path, pack.instructions), pack)
    elif arm == "contact_crops":
        try:  # missing, unreadable or empty contact.json -> fail closed, no API call
            c = json.loads((out_dir / "contact.json").read_text())
            crows = {r[0]: r for r in c["rows"]}
        except (OSError, ValueError, KeyError, TypeError):
            crows = {}
        if crows:
            fr = _spread(sorted(crows), frames_per_panel)
            findings = _zones_request(client, spend, model, effort, arm, video_path, vhash, fr, [f"frame {f} t={f / c['fps']:.2f}s" for f in fr],
                                      c["fps"], c.get("frame_size"), [crows[f] for f in fr], run, pack)
        else:
            findings = [{"panel": a, "condition": "unverifiable", "confidence": 0, "t_s": None, "evidence": "no glove-skin contact window found"}
                        for a in pack.areas]
    elif arm == "shuffled_frames" or (arm == "uniform_frames" and pack.track_concepts):  # glow: one request; car uniform stays per panel
        rows, fps, size, _ = _load(panels, claims, out_dir)
        total = _sam_frames(video_path, fps) or max((r[0] for rs in rows.values() for r in rs), default=0) + 1
        fr, seed = _spread(list(range(total)), frames_per_panel), None
        labels = [f"frame {f} t={f / fps:.2f}s" for f in fr]
        if arm == "shuffled_frames":
            seed = int(vhash[:8], 16)  # fixed per video: same order every run
            random.Random(seed).shuffle(fr)
            labels = [f"image {k}" for k in range(1, len(fr) + 1)]
        findings = _zones_request(client, spend, model, effort, arm, video_path, vhash, fr, labels, fps, size, [None] * len(fr), run, pack, seed)
    else:
        rows, fps, size, claims = _load(panels, claims, out_dir)
        total = None
        for panel in pack.areas:
            boxed = {r[0]: r for r in rows.get(panel, [])}
            if arm == "sam_crops":
                frames = _spread(sorted(boxed), frames_per_panel)
            elif arm == "voice_frames":
                wins = [frame_window(SimpleNamespace(t_start_s=c["t_start_s"], t_end_s=c["t_end_s"]), fps)
                        for c in map(_as_dict, claims) if c.get("panel") == panel]
                frames = _spread(sorted(f for f in boxed if any(a <= f <= b for a, b in wins)), frames_per_panel)
            else:
                total = total or _sam_frames(video_path, fps) or max((r[0] for rs in rows.values() for r in rs), default=0) + 1
                frames = _spread(list(range(total)), frames_per_panel)
            if arm == "voice_frames" and 0 < len(frames) < frames_per_panel:
                log.warning("voice_frames: only %d/%d frames for %r", len(frames), frames_per_panel, panel)
            if frames:
                findings += _frame_request(client, spend, model, effort, arm, video_path, vhash, panel, frames, fps,
                                           size, boxed if arm == "sam_crops" else None, run, pack)
    result = {"findings": findings}
    for name in (f"findings.{arm}.json", f"findings.{arm}.run{run}.json"):  # gate.kill_matrix votes over the run<N> files
        (out_dir / name).write_text(json.dumps(result, indent=2))
    return result


def _sam_frames(video_path, fps):
    """Frame count on the SAM timeline (fps) of the masked video, from its own duration."""
    vfps, _, n = se.probe(video_path)
    return round(n / vfps * fps) if vfps and n else 0


def _as_dict(c):
    return c._asdict() if hasattr(c, "_asdict") else c


def main(argv=None):
    ap = argparse.ArgumentParser(description="Judge one run directory (car by default).")
    ap.add_argument("run_dir")
    add_pack_arg(ap)
    ap.add_argument("--arm", choices=ARMS, default="sam_crops")
    ap.add_argument("--run", type=int, default=1)
    a = ap.parse_args(argv)
    from bw.config import client
    r = Path(a.run_dir)
    print(json.dumps(judge_car(client(), r / "video.masked.mp4", arm=a.arm, run_dir=r, run=a.run, spend=SpendLog(),
                                  pack=pack_for_run(r, a.pack)), indent=2))


if __name__ == "__main__":
    main()
