"""One command per car: mask -> track panels -> transcribe claims -> judge every arm -> ledgers -> gate -> hero clip."""
import argparse
import json
from pathlib import Path

from bw import render
from bw import sam_events as se
from bw.car_judge import ARMS, DEFAULT_ESTIMATE_USD, judge_car
from bw.car_panels import frame_size_from_wire, track_panels, write_panels
from bw.ledger import build_ledger, write_ledger
from bw.pricing import ABLATION_CAP_USD, VOICE_USD_PER_HOUR, sam_video_cost_usd
from bw.privacy import CONCEPTS, mask_video
from bw.spend import SPEND_PATH, SpendCapExceeded, SpendLog
from bw.voice_claims import claims_from_turns, extract_audio, transcribe, write_claims

PRE_GATE_CAP_USD = 40.0


def spend_cap(out_dir="results") -> float:
    """$40 until <out_dir>/gate.json says pass: true, then the full $90."""
    try:
        passed = json.loads((Path(out_dir) / "gate.json").read_text()).get("pass") is True
    except (OSError, ValueError, AttributeError):
        passed = False
    return ABLATION_CAP_USD if passed else PRE_GATE_CAP_USD


def estimate_usd(video, arms, runs) -> float:
    """Upper-ish bound: every SAM concept on the 10 fps copy, the audio, and one default Wonder call per arm per run."""
    fps, _, n = se.probe(se.sam_input(video))
    frames = round(n / fps * se.SAM_FPS) if fps else n
    sam = (len(CONCEPTS) + len(se.CAR_CONCEPTS)) * sam_video_cost_usd(frames)
    return sam + (n / fps if fps else 0) / 3600 * VOICE_USD_PER_HOUR + len(arms) * runs * DEFAULT_ESTIMATE_USD


def run_car(run_dir, *, client, http, arms=ARMS, runs=3, spend_path=SPEND_PATH, out_dir="results"):
    if runs < 1:
        raise ValueError("runs must be >= 1")
    run = Path(run_dir)
    video = run / "video.mp4"
    cap = spend_cap(out_dir)
    spend = SpendLog(spend_path, cap_usd=cap)
    est = estimate_usd(video, arms, runs)
    if spend.total() + est > cap:
        raise SpendCapExceeded(f"spent ${spend.total():.2f} + est ${est:.2f} would exceed ${cap:.0f} (results/gate.json pass lifts it to $90)")

    masked = mask_video(client, video, run / "video.masked.mp4", spend=spend)
    # only privacy detection ever sees the unmasked video; panels are tracked on the masked copy
    # (sam_input gives it its own sam-input.video.masked.mp4, so reruns stay cached)
    tracks = track_panels(client, masked, spend=spend)
    fps, size, nframes = se.probe(se.sam_input(masked))
    for c in se.CAR_CONCEPTS:  # displayed size from the wire beats the probed size
        wire = frame_size_from_wire((run / "sam" / f"{c}.txt").read_text())
        if wire:
            size = wire
            break
    write_panels(run / "panels.json", tracks, fps, size, n_frames=nframes)
    pj = json.loads((run / "panels.json").read_text())

    claims = claims_from_turns(transcribe(http, extract_audio(video), spend=spend))
    write_claims(run / "claims.json", claims)

    present = {p for p, rows in pj["panels"].items() if rows}
    for arm in arms:
        for r in range(1, runs + 1):
            found = judge_car(client, masked, arm=arm, run_dir=run, run=r, spend=spend)
        write_ledger(run / f"ledger.{arm}.json", build_ledger(claims, found["findings"], present))

    if (run / "truth.yaml").exists():
        from bw.gate import score_gate
        g = score_gate([run])
        (run / "gate.json").write_text(json.dumps(g, indent=2))  # one-car score; bw.gate owns results/gate.json for the whole set
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        if spend_cap(out_dir) == PRE_GATE_CAP_USD:  # never overwrite a passing gate
            (Path(out_dir) / "gate.json").write_text(json.dumps(g, indent=2))
        print("GATE: PASS" if g["pass"] else f"GATE: FAIL [{', '.join(g['fails'])}]")

    hero_arm = "sam_crops" if "sam_crops" in arms else arms[0]
    bad = [r for r in json.loads((run / f"ledger.{hero_arm}.json").read_text()) if r["status"] == "CONTRADICTED" and r["t_s"] is not None]
    if bad:
        render.render_ledger_clip(masked, run / "panels.json", run / f"ledger.{hero_arm}.json", run / "hero.mp4",
                                  panel=bad[0]["panel"], t_s=bad[0]["t_s"])
    print(f"spend so far: ${spend.total():.2f} of ${cap:.0f}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the full walkaround pipeline for one car directory.")
    ap.add_argument("run_dir")
    ap.add_argument("--arms", nargs="+", choices=ARMS, default=ARMS)
    ap.add_argument("--runs", type=int, default=3)
    a = ap.parse_args(argv)
    if a.runs < 1:
        ap.error("--runs must be >= 1")
    import httpx
    from bw.config import client
    with httpx.Client(timeout=120) as http:
        run_car(a.run_dir, client=client(), http=http, arms=a.arms, runs=a.runs)


if __name__ == "__main__":
    main()
