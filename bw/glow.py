"""Glow Check, one command per glove removal: mask -> SAM glove + hand -> contact windows -> Wonder arms -> sealed prediction
-> spoken verdict. The truth photos come AFTER this prints "prediction committed" (docs/glow-protocol-v1.md section 2).

uv run python -m bw.glow runs/D01 [--from raw/clip.mp4] [--no-speak] [--cap-usd 40]
Grade later:  uv run python -m bw.uv_truth grade runs/D01 --threshold-mm2 X ; uv run python -m bw.zone_gate runs/D*
"""
import argparse
import json
import os
from pathlib import Path

from bw import sam_events as se
from bw.car_judge import judge_car
from bw.car_panels import frame_size_from_wire
from bw.contact import write_contact
from bw.packs import load_pack, pack_for_run, record_pack
from bw.predict import predict, refuse_late, seal_secondary
from bw.privacy import mask_video
from bw.spend import SPEND_PATH, SpendLog

ARMS = ("contact_crops", "shuffled_frames", "uniform_frames", "whole_video")  # contact_crops first: it is the sealed prediction


def track(client, masked, pack, spend) -> tuple:
    """One SAM request per track concept on the masked copy; raw text to <run>/sam/<concept>.txt (cached)."""
    video = se.sam_input(masked)
    fps, probed, n = se.probe(video)
    sam_dir = Path(masked).parent / "sam"
    sam_dir.mkdir(exist_ok=True)
    f = se.SamFile(client, video)
    try:
        raws = se.segment_many(client, video, [(c, f"glow {masked} {c}", None) for c in pack.track_concepts], sam_file=f, nframes=n, spend=spend)
    finally:
        f.delete()
    for c, raw in zip(pack.track_concepts, raws):
        (sam_dir / f"{c}.txt").write_text(raw)
    size = next((s for s in map(frame_size_from_wire, raws) if s), probed)
    return fps, size, n


def run_glow(run_dir, *, client, arms=ARMS, spend_path=SPEND_PATH, cap_usd=40.0, speak_client=None, speak=True) -> dict:
    run = Path(run_dir)
    refuse_late(run)  # before any spend: a run whose truth photos exist can never be sealed
    pack = pack_for_run(run, load_pack("doffing"))
    record_pack(run, pack)
    spend = SpendLog(spend_path, cap_usd=cap_usd)
    masked = mask_video(client, run / "video.mp4", run / "video.masked.mp4", spend=spend, pack=pack)
    fps, size, n = track(client, masked, pack, spend)
    (run / "panels.json").write_text(json.dumps({"panels": {}, "fps": fps, "frame_size": size, "n_frames": n}))  # frame arms read fps/size
    c = write_contact(run, pack)
    print(f"contact: {len(c['windows'])} window(s), {len(c['rows'])} frame(s)")
    judge_car(client, masked, arm=arms[0], run_dir=run, spend=spend, pack=pack)
    p = predict(run, arms[0])  # sealed now: nothing after this can block or change it
    print(f"prediction committed: {p['sealed_commit'][:12]}")
    if speak:
        try:
            from bw.speak import speak as say
            print("verdict:", say(run, speak_client))
        except Exception as e:
            print(f"warning: verdict not spoken ({e!r}); read card.png")
    for arm in arms[1:]:
        try:
            judge_car(client, masked, arm=arm, run_dir=run, spend=spend, pack=pack)
        except Exception as e:  # spend cap, API or ffmpeg error: this arm scores unverifiable, the run goes on
            print(f"warning: secondary arm {arm} failed ({e!r})")
    s = seal_secondary(run)
    print(f"secondary findings committed: {s[:12]}" if s else "no secondary findings to commit")
    print(f"spend so far: ${spend.total():.2f} of ${cap_usd:.0f}")
    print("NOW take the truth photos (back, palm)")
    return p


def main(argv=None):
    os.environ.setdefault("BW_PROTOCOL", "glow")
    ap = argparse.ArgumentParser(description="Glow Check pipeline for one glove removal.")
    ap.add_argument("run_dir")
    ap.add_argument("--from", dest="src", help="glasses export to ingest into run_dir first")
    ap.add_argument("--arms", nargs="+", default=list(ARMS))
    ap.add_argument("--cap-usd", type=float, default=40.0)
    ap.add_argument("--spend-log", default=SPEND_PATH)
    ap.add_argument("--no-speak", action="store_true")
    ap.add_argument("--no-llm-speak", action="store_true", help="speak the template sentence, no muse-spark call")
    a = ap.parse_args(argv)
    if a.arms[0] != "contact_crops":
        ap.error("the first arm is the sealed prediction and must be contact_crops (protocol section 4)")
    if a.src:
        from bw.ingest import ingest
        ingest(a.src, a.run_dir, pack="doffing")
    from bw.config import client as make_client
    client = make_client()
    run_glow(a.run_dir, client=client, arms=tuple(a.arms), spend_path=a.spend_log, cap_usd=a.cap_usd,
             speak_client=None if a.no_llm_speak else client, speak=not a.no_speak)


if __name__ == "__main__":
    main()
