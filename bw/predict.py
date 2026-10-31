"""Seal Wonder's zone prediction in git BEFORE the truth photo exists, then draw the prediction card.

uv run python -m bw.predict runs/D01 [--arm contact_crops] [--no-commit]
"""
import argparse
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw

from bw.cache import file_sha256
from bw.zone_gate import PRIMARY, ZONES, predicted

COLOURS = {"contaminated": "#e0302a", "clean": "#2fa84f", "unverifiable": "#8a8a8a"}
LATE = ("truth.json", "uv_back.jpg", "uv_palm.jpg")


def _git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def refuse_late(run_dir):
    late = [n for n in LATE if (Path(run_dir) / n).exists()]
    if late:
        raise SystemExit(f"{run_dir}: {', '.join(late)} already exist; the prediction must be committed before the truth photos (protocol section 2)")


def predict(run_dir, arm=PRIMARY, commit=True) -> dict:
    rd = Path(run_dir)
    refuse_late(rd)
    src = rd / f"findings.{arm}.json"
    zones = predicted(json.loads(src.read_text())["findings"])
    pred = {"run": rd.name, "arm": arm, "zones": zones, "findings_sha256": file_sha256(src),
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "git_commit": _git("rev-parse", "HEAD", cwd=rd)}
    path = rd / "prediction.json"
    path.write_text(json.dumps(pred, indent=1))
    if commit:
        sealed = [path.name, *sorted(f.name for f in rd.glob("findings.*.json"))]  # every arm, so none can be re-run after the light
        _git("add", "-f", *sealed, cwd=rd)
        _git("commit", "-q", "-m", f"predict: {rd.name} {arm}", "--", *sealed, cwd=rd)  # only these files, never other staged work
        pred["sealed_commit"] = _git("rev-parse", "HEAD", cwd=rd)
    card(pred, file_sha256(path), rd / "card.png")
    return pred


def seal_secondary(run_dir):
    """Second commit `predict: Dnn secondary` with findings files added or changed after the seal; None when nothing is new."""
    rd = Path(run_dir)
    refuse_late(rd)
    primary = f"findings.{json.loads((rd / 'prediction.json').read_text())['arm']}.json"
    files = sorted(f.name for f in rd.glob("findings.*.json") if f.name != primary)  # the primary stays as sealed with prediction.json
    if not files:
        return None
    _git("add", "-f", *files, cwd=rd)
    if not _git("diff", "--cached", "--name-only", "--", *files, cwd=rd):
        return None
    _git("commit", "-q", "-m", f"predict: {rd.name} secondary", "--", *files, cwd=rd)
    return _git("rev-parse", "HEAD", cwd=rd)


def card(pred, sha, out):
    """Two hands, four zones each (back, palm, thumb, wrist), coloured by prediction; hash and time underneath."""
    img = Image.new("RGB", (720, 420), "#111111")
    d = ImageDraw.Draw(img)
    for h, side in enumerate(("left", "right")):
        x0 = 40 + h * 350
        d.text((x0, 16), f"{side.upper()} HAND", fill="#ffffff")
        for i, part in enumerate(("back of hand", "palm", "thumb", "wrist")):
            z = f"{side} {part}"
            c = pred["zones"][z]
            box = [x0, 40 + i * 70, x0 + 300, 100 + i * 70]
            d.rectangle(box, fill=COLOURS[c])
            d.text((box[0] + 10, box[1] + 22), f"{part}: {c.upper()}", fill="#ffffff")
    d.text((40, 330), f"{pred['run']}  arm {pred['arm']}", fill="#dddddd")
    d.text((40, 350), f"prediction sha256 {sha[:16]}  {pred['created_utc']}", fill="#dddddd")
    d.text((40, 370), f"sealed in git {pred.get('sealed_commit', 'not committed')[:12]} before the truth photo", fill="#dddddd")
    img.save(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Commit the zone prediction before the truth photo.")
    ap.add_argument("run_dir")
    ap.add_argument("--arm", default=PRIMARY)
    ap.add_argument("--no-commit", action="store_true")
    a = ap.parse_args(argv)
    p = predict(a.run_dir, a.arm, commit=not a.no_commit)
    print(json.dumps(p["zones"], indent=1))
    print(f"-> {Path(a.run_dir) / 'card.png'}  commit {p.get('sealed_commit', '-')}")


if __name__ == "__main__":
    main()
