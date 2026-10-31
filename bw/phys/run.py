"""g From a Phone: video -> SAM track -> calibrated fits -> model choice -> report.html + overlay.mp4.

uv run python -m bw.phys.run runs/p01/video.mp4 --target "red ball" --reference "credit card" --length-m 0.5 [--no-wonder]
"""
import argparse
import json
import os
from pathlib import Path

import numpy as np

from bw.config import client as make_client
from bw.phys.calibrate import PRESETS_MM, preset_for, scale_from_manual, scale_from_reference
from bw.phys.fit import fit_all
from bw.phys.judge import ChoiceRejected, choose_model
from bw.phys.stabilize import card_stats, stabilize_card
from bw.phys.report import footer_html, render_overlay, report_html
from bw.phys.track import track_object
from bw.spend import SPEND_PATH, SpendLog


class _LazyClient:
    """Builds the API client (and reads the key) only when a request is really sent; cached reruns never do."""
    _c = None

    def __getattr__(self, name):
        if self._c is None:
            self._c = make_client()
        return getattr(self._c, name)


def main(argv=None):
    os.environ.setdefault("BW_PROTOCOL", "phys")
    ap = argparse.ArgumentParser(description="Measure a physical constant from a phone video of a moving object.")
    ap.add_argument("video")
    ap.add_argument("--target", required=True, help="SAM concept for the moving object, e.g. 'red ball'")
    ap.add_argument("--reference", help=f"SAM concept for the scale object; presets: {', '.join(PRESETS_MM)}")
    ap.add_argument("--reference-width-mm", type=float, help="width of a reference that is not a preset")
    ap.add_argument("--scale-mm-per-px", type=float, help="manual scale; overrides the reference")
    ap.add_argument("--length-m", type=float, help="pendulum string length (pivot to centre of mass) -> g")
    ap.add_argument("--mass-kg", type=float, help="mass on the spring -> k")
    ap.add_argument("--stabilize-card", action="store_true",
                    help="head-worn camera: measure the target relative to the card on every frame (needs --reference; removes "
                         "translation and zoom, not roll)")
    ap.add_argument("--no-wonder", action="store_true", help="pick the lowest-AIC model; no Muse call")
    ap.add_argument("--out-dir", help="default: the video's directory")
    ap.add_argument("--cap-usd", type=float, help="hard spend cap for this run (default: the SpendLog default)")
    ap.add_argument("--spend-log", default=SPEND_PATH)
    a = ap.parse_args(argv)

    width_mm = a.reference_width_mm or (preset_for(a.reference) if a.reference else None)
    if a.scale_mm_per_px is None and width_mm is None:
        ap.error("need a scale: --reference with a preset name, --reference + --reference-width-mm, or --scale-mm-per-px")

    if a.stabilize_card and (not a.reference or a.scale_mm_per_px is not None):
        ap.error("--stabilize-card needs --reference (the card is the anchor) and no --scale-mm-per-px")

    out = Path(a.out_dir or Path(a.video).parent)
    out.mkdir(parents=True, exist_ok=True)
    client, spend = _LazyClient(), SpendLog(a.spend_log, **({} if a.cap_usd is None else {"cap_usd": a.cap_usd}))
    spent_before = spend.total()
    traj = track_object(client, a.video, a.target, reference_phrase=a.reference if a.scale_mm_per_px is None else None, spend=spend)
    (out / "trajectory.json").write_text(json.dumps(traj, indent=1))

    if a.stabilize_card:
        stab = stabilize_card(traj, width_mm)  # CardLost (a clear error) when the card is found in under 70% of frames
        scale = stab["scale"]
        t_fit, x_fit, y_fit = np.array(stab["t_s"]), np.array(stab["x_m"]), np.array(stab["y_m"])
        traj_view = {**traj, "t_s": stab["t_s"], "cx": stab["cx"], "cy": stab["cy"], "n": len(stab["t_s"])}
        (out / "trajectory-stabilized.json").write_text(json.dumps(stab, indent=1))
    else:
        scale = scale_from_manual(a.scale_mm_per_px) if a.scale_mm_per_px is not None else scale_from_reference(traj["reference"]["width_px"], width_mm)
        m = scale["m_per_px"]
        t_fit, x_fit, y_fit, traj_view = np.array(traj["t_s"]), np.array(traj["cx"]) * m, np.array(traj["cy"]) * m, traj
    m = scale["m_per_px"]
    fits = fit_all(t_fit, x_fit, y_fit, length_m=a.length_m, mass_kg=a.mass_kg, scale_rel_unc=scale["rel_unc"])
    capture = {"mode": "glasses-stabilized" if a.stabilize_card else "tripod", "stabilized": a.stabilize_card, **{
        k: None if v is None else round(v, 2) for k, v in (stab if a.stabilize_card else card_stats(traj)).items()
        if k in ("card_frames_found_pct", "max_card_scale_change_pct")}}
    context = {"target": a.target, "reference": a.reference, "length_m": a.length_m, "mass_kg": a.mass_kg,
               "fps": traj["fps"], "samples": len(t_fit), "duration_s": round(t_fit[-1] - t_fit[0], 2),
               "scale_mm_per_px": round(m * 1000, 5), "scale_rel_unc": round(scale["rel_unc"], 4), "capture": capture}
    try:
        choice = choose_model(client, fits, context=context, no_wonder=a.no_wonder, spend=spend, note=f"phys judge {out}")
    except ChoiceRejected as e:
        choice = choose_model(None, fits, no_wonder=True)
        choice["caveats"].insert(0, f"Wonder's choice was rejected ({e}); fell back to lowest AIC")
    (out / "fits.json").write_text(json.dumps({"scale": scale, "context": context, "choice": choice, "fits": fits}, indent=1))

    cached = spend.total() == spent_before  # nothing new was billed: SAM and the judge came from cache
    footer = footer_html(Path(a.video).parent, fits, choice, context, cached=cached)  # provenance, cost, capture badge
    (out / "report.html").write_text(report_html(traj_view, fits, choice, scale=scale, title=out.name, footer=footer))
    chosen = next(f for f in fits if f["model"] == choice["chosen_model"])
    render_overlay(a.video, traj_view, chosen, m, out / "overlay.mp4")
    head = ", ".join(f"{k}={v['value']:.4g}±{v['se']:.2g} {v['unit']}" for k, v in choice["physical_params"].items())
    if a.stabilize_card:
        print(f"stabilised on the card: found in {capture['card_frames_found_pct']:.0f}% of frames, "
              f"card scale changed up to {capture['max_card_scale_change_pct']:.1f}%, {stab['n_interpolated']} interpolated, {stab['n_missing']} missing")
    print(f"{choice['chosen_model']}: {head}\n-> {out / 'report.html'}, {out / 'overlay.mp4'}")


if __name__ == "__main__":
    main()
