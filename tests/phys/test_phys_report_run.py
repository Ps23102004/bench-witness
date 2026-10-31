import json
import subprocess
from types import SimpleNamespace as NS

import numpy as np
import pytest

import bw.phys.track as track
from bw.phys import run as run_mod
from bw.phys.fit import fit_all
from bw.phys.judge import choose_model
from bw.phys.report import render_overlay, report_html
from phys_synth import pendulum, wire

FPS = 10.0
SCALE = 0.0856 / 214.0  # m per px


def traj_from(t, x, y):
    """Pixel trajectory dict like track_object returns (x,y metres -> px)."""
    return {"t_s": list(t), "cx": list(x / SCALE), "cy": list(y / SCALE), "w": [30.0] * len(t), "h": [30.0] * len(t),
            "n": len(t), "fps": 30.0, "frame_size": [1280, 720], "target_phrase": "red ball",
            "reference": {"phrase": "credit card", "width_px": [214.0] * 5}}


def test_report_html_is_self_contained(tmp_path):
    t, x, y, _ = pendulum()
    fits = fit_all(t, x, y, length_m=0.5)
    choice = choose_model(None, fits, no_wonder=True)
    html = report_html(traj_from(t, x, y), fits, choice, scale={"m_per_px": SCALE, "rel_unc": 0.005, "source": "reference"}, title="p01")
    assert html.startswith("<!doctype html>") and "data:image/png;base64," in html
    assert "<style>" in html and "http://" not in html and "https://" not in html
    for m in ("free_fall", "damped_pendulum", "projectile"):
        assert m in html
    assert "±" in html and "damped_pendulum" in html


@pytest.fixture
def sim_video(tmp_path):
    video = tmp_path / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=128x72:rate=10:duration=2",
                    "-pix_fmt", "yuv420p", str(video)], check=True)
    return video


def test_overlay_mp4_renders(sim_video, tmp_path):
    n = 20
    t = np.arange(n) / FPS
    px = 64 + 20 * np.cos(2 * np.pi * t / 1.0)
    tr = {"t_s": list(t), "cx": list(px), "cy": [36.0] * n, "w": [8.0] * n, "h": [8.0] * n, "n": n, "fps": FPS, "frame_size": [128, 72]}
    resid = [0.0] * n
    fit = {"model": "damped_pendulum", "residual_x": resid, "residual_y": resid}
    out = render_overlay(sim_video, tr, fit, 1.0, tmp_path / "overlay.mp4")  # scale 1 m/px: fit curve == data
    assert out.exists() and out.stat().st_size > 0
    r = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries", "stream=nb_read_frames",
                        "-of", "csv=p=0", str(out)], capture_output=True, text=True, check=True)
    assert int(r.stdout.strip()) >= 15


def test_run_cli_end_to_end_no_wonder(tmp_path, monkeypatch, sim_video):
    monkeypatch.chdir(tmp_path)
    run_dir = tmp_path / "runs" / "p01"
    run_dir.mkdir(parents=True)
    video = run_dir / "video.mp4"
    sim_video.replace(video)
    t, x, y, _ = pendulum(seconds=12.0, fps=FPS * 3)
    n = len(t)
    ball = wire({f: [(1, x[f] / SCALE, y[f] / SCALE, 30, 30)] for f in range(n)}, w=1280, h=720)
    card = wire({f: [(2, 900, 600, 214 + (f % 2), 135)] for f in range(n)}, w=1280, h=720)
    wires = {"red ball": ball, "credit card": card}

    class Client:
        files = NS(create=lambda file, purpose: NS(id="file-1"), delete=lambda i: None)
        responses = NS(create=None)
    def respond(**kw):
        yield NS(type="response.output_text.delta", delta=wires[kw["input"][0]["content"][0]["text"]])
        yield NS(type="response.completed", response=NS(usage=NS(video_frames_processed=100)))
    Client.responses = NS(create=respond)
    monkeypatch.setattr(track, "sam_input", lambda p: p)
    monkeypatch.setattr(track, "probe", lambda p: (FPS * 3, (1280, 720), n))
    monkeypatch.setattr(run_mod, "make_client", lambda: Client)

    rc = run_mod.main([str(video), "--target", "red ball", "--reference", "credit card", "--length-m", "0.5",
                       "--no-wonder", "--spend-log", str(tmp_path / "spend.jsonl")])
    assert rc in (0, None)
    for name in ("trajectory.json", "fits.json", "report.html", "overlay.mp4"):
        assert (run_dir / name).exists(), name
    fits = json.loads((run_dir / "fits.json").read_text())
    assert fits["choice"]["chosen_model"] == "damped_pendulum"
    assert fits["choice"]["physical_params"]["g"]["value"] == pytest.approx(9.80665, rel=0.05)
    assert fits["scale"]["source"] == "reference"
    assert {f["model"] for f in fits["fits"]} >= {"free_fall", "damped_pendulum"}
    page = (run_dir / "report.html").read_text()
    assert "Provenance" in page and "protocol" in page and "phone on tripod" in page  # footer is wired into the run


def test_run_rejects_missing_scale(tmp_path, monkeypatch):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x")
    with pytest.raises(SystemExit):
        run_mod.main([str(video), "--target", "red ball"])
