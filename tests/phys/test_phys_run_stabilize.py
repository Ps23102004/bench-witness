import json
import subprocess
from types import SimpleNamespace as NS

import numpy as np
import pytest

import bw.phys.track as track
from bw.phys import run as run_mod
from bw.phys.stabilize import CardLost
from phys_synth import G, handheld, pendulum, wire

FPS = 30.0


@pytest.fixture
def clip(tmp_path, monkeypatch):
    """runs/G1/video.mp4 plus a fake SAM that returns a head-motion ball track and a card track missing `drop` frames."""
    monkeypatch.chdir(tmp_path)
    run_dir = tmp_path / "runs" / "G1"
    run_dir.mkdir(parents=True)
    video = run_dir / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=128x72:rate=10:duration=2", "-pix_fmt", "yuv420p", str(video)], check=True)
    t, x, y, _ = pendulum(L=0.5, seconds=12.0, fps=FPS)
    n = len(t)

    def setup(drop=(), motion=True):
        h = handheld(t, x, y, walk_px=12.0 if motion else 0.0, zoom=0.05 if motion else 0.0, drop=drop)
        ref = h["reference"]
        fr = np.rint(np.array(ref["t_s"]) * FPS).astype(int)
        card = {int(f): [(2, ref["cx"][i], ref["cy"][i], ref["width_px"][i], ref["h"][i])] for i, f in enumerate(fr)}
        ball = {f: [(1, h["cx"][f], h["cy"][f], 30, 30)] for f in range(n)}
        wires = {"orange ball": wire(ball), "credit card": wire(card)}

        class Client:
            files = NS(create=lambda file, purpose: NS(id="file-1"), delete=lambda i: None)
            responses = NS(create=None)

        def respond(**kw):
            yield NS(type="response.output_text.delta", delta=wires[kw["input"][0]["content"][0]["text"]])
            yield NS(type="response.completed", response=NS(usage=NS(video_frames_processed=100)))
        Client.responses = NS(create=respond)
        monkeypatch.setattr(track, "sam_input", lambda p: p)
        monkeypatch.setattr(track, "probe", lambda p: (FPS, (1280, 720), n))
        monkeypatch.setattr(run_mod, "make_client", lambda: Client)
        return run_dir

    def run(*extra):
        return run_mod.main([str(video), "--target", "orange ball", "--reference", "credit card", "--length-m", "0.5", "--no-wonder",
                             "--spend-log", str(tmp_path / "spend.jsonl"), "--out-dir", str(run_dir / "measure"), *extra])
    return NS(setup=setup, run=run, out=run_dir / "measure")


def fits_of(out):
    return json.loads((out / "fits.json").read_text())


def test_stabilised_run_recovers_g_and_sets_capture(clip, capsys):
    clip.setup()
    clip.run("--stabilize-card")
    doc = fits_of(clip.out)
    g = doc["choice"]["physical_params"]["g"]["value"]
    assert g == pytest.approx(G, rel=0.03)
    cap = doc["context"]["capture"]
    assert cap["mode"] == "glasses-stabilized" and cap["stabilized"] is True
    assert cap["card_frames_found_pct"] == 100.0 and 5 < cap["max_card_scale_change_pct"] < 12
    assert doc["scale"]["source"] == "reference-stabilized"
    assert (clip.out / "report.html").exists() and (clip.out / "overlay.mp4").exists()
    assert "stabilised on the card: found in 100%" in capsys.readouterr().out


def test_default_run_is_tripod_and_unchanged(clip):
    clip.setup(motion=False)
    clip.run()
    doc = fits_of(clip.out)
    assert doc["context"]["capture"]["mode"] == "tripod" and doc["context"]["capture"]["stabilized"] is False
    assert doc["context"]["capture"]["card_frames_found_pct"] == 100.0
    assert doc["scale"]["source"] == "reference" and not (clip.out / "trajectory-stabilized.json").exists()
    assert doc["choice"]["physical_params"]["g"]["value"] == pytest.approx(G, rel=0.03)


def test_stabilised_run_refuses_a_lost_card(clip):
    clip.setup(drop={k for k in range(360) if k % 8 < 4})
    with pytest.raises(CardLost, match="card found in 50%"):
        clip.run("--stabilize-card")


def test_stabilize_needs_a_reference(clip):
    clip.setup()
    with pytest.raises(SystemExit):
        run_mod.main(["x.mp4", "--target", "orange ball", "--scale-mm-per-px", "0.4", "--stabilize-card"])
