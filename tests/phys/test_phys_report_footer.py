import hashlib
import json

import pytest

from bw.cache import cached
from bw.phys import report
from bw.phys.fit import fit_all
from bw.phys.judge import build_prompt, choose_model, judge_key
from phys_synth import pendulum

SCALE = {"m_per_px": 0.0856 / 214.0, "rel_unc": 0.005, "source": "reference"}
GIT = {"commit": "af351b0c0ffee1234567890af351b0c0ffee123", "dirty": False, "dirty_paths": []}
HOSTILE = "<script>alert('x')</script>"


@pytest.fixture
def world(tmp_path):
    """A clip dir with video.mp4, a spend log with two lines for it, an unsealed repo dir, and fits."""
    clip = tmp_path / "runs" / "G1"
    (clip / "measure").mkdir(parents=True)
    (clip / "video.mp4").write_bytes(b"not really a video")
    spend = tmp_path / "spend.jsonl"
    rows = [{"ts": "t", "model": "sam-3.1", "usage": {"video_frames_processed": 300}, "cost_usd": 0.06, "note": f"{clip}/video.mp4 orange ball"},
            {"ts": "t", "model": "muse-wonder-1.0", "usage": {"input_tokens": 1000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 0}},
             "cost_usd": 0.006, "note": f"phys judge {clip}/measure"},
            {"ts": "t", "model": "sam-3.1", "usage": None, "cost_usd": 9.0, "note": f"{tmp_path}/runs/OTHER/video.mp4 orange ball"}]
    spend.write_text("".join(json.dumps(r) + "\n" for r in rows))
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    t, x, y, _ = pendulum()
    fits = fit_all(t, x, y, length_m=0.5)
    return type("W", (), {"tmp": tmp_path, "clip": clip, "spend": spend, "repo": repo, "fits": fits,
                          "choice": choose_model(None, fits, no_wonder=True)})


def foot(w, context=None, **kw):
    kw.setdefault("git", GIT)
    return report.footer_html(w.clip, w.fits, w.choice, context, repo=w.repo, spend_path=w.spend, cache_dir=w.tmp / "cache", **kw)


def test_footer_has_every_provenance_field(world):
    (world.repo / "docs" / "phys-protocol.sha256").write_text("ab" * 32 + "  phys-protocol-v1.md  2026-10-31T09:00:00+00:00\n")
    h = foot(world, {"capture": {"mode": "tripod"}})
    sha = hashlib.sha256(b"not really a video").hexdigest()
    assert "protocol sealed" in h and "ab" * 6 in h and "2026-10-31T09:00:00" in h
    assert "af351b0c0f" in h and "clean" in h
    assert sha in h and "video.mp4" in h
    assert "muse-wonder-1.0" in h and "sam-3.1" in h
    assert "$0.07" in h and "2 API calls" in h  # OTHER's $9 line is not this clip's
    assert "CACHED" not in h


def test_missing_seal_says_not_sealed(world):
    h = foot(world)
    assert "protocol not sealed" in h and "protocol sealed" not in h


def test_dirty_tree_and_unknown_commit(world):
    assert "dirty" in foot(world, git={**GIT, "dirty": True})
    assert "commit unknown" in foot(world, git={"commit": None, "dirty": None, "dirty_paths": []})


def test_cached_label(world):
    assert "CACHED" in foot(world, cached=True)


def test_no_spend_lines_means_cost_not_recorded(world):
    world.spend.write_text("")
    h = foot(world)
    assert "cost not recorded" in h and "per walkaround" not in h


def test_missing_spend_file_and_video(world):
    world.spend.unlink()
    (world.clip / "video.mp4").unlink()
    h = foot(world)
    assert "cost not recorded" in h and "video.mp4 not found" in h


def test_tripod_vs_glasses_badge(world):
    tripod = foot(world, {"capture": {"mode": "tripod", "stabilized": False}})
    glasses = foot(world, {"capture": {"mode": "glasses-stabilized", "stabilized": True, "card_frames_found_pct": 97.5,
                                       "max_card_scale_change_pct": 3.2}})
    assert "phone on tripod" in tripod and "Ray-Ban Meta" not in tripod
    assert "Ray-Ban Meta, card-stabilised" in glasses and "phone on tripod" not in glasses
    assert "97.5%" in glasses and "3.2%" in glasses


@pytest.mark.parametrize("context", [None, {}, {"capture": None}, {"capture": "glasses"}, {"capture": {}}, {"capture": {"mode": None}}])
def test_missing_or_malformed_capture_means_tripod(world, context):
    assert "phone on tripod" in foot(world, context)


def test_unknown_capture_mode_is_shown_escaped_not_called_tripod(world):
    h = foot(world, {"capture": {"mode": HOSTILE}})
    assert HOSTILE not in h and "&lt;script&gt;" in h and "phone on tripod" not in h


def test_prompt_hash_from_judge_cache_key(world):
    ctx = {"target": "orange ball", "capture": {"mode": "tripod"}}
    world.choice = dict(world.choice, source="wonder")
    prompt = build_prompt(world.fits, ctx)
    cached(judge_key(prompt), lambda: "{}", cache_dir=world.tmp / "cache")
    h = foot(world, ctx)
    assert judge_key(prompt)[:16] in h
    # capture added to the context after the model call: the key still resolves without it
    (world.tmp / "cache" / f"{judge_key(prompt)}.txt").unlink()
    prompt0 = build_prompt(world.fits, {"target": "orange ball"})
    cached(judge_key(prompt0), lambda: "{}", cache_dir=world.tmp / "cache")
    assert judge_key(prompt0)[:16] in foot(world, ctx)


def test_prompt_hash_absent_for_aic_choice_or_cache_miss(world):
    assert "no model call" in foot(world, {"target": "x"})
    world.choice = dict(world.choice, source="wonder")
    assert "not in cache" in foot(world, {"target": "x"})


def test_hostile_strings_are_escaped_everywhere(world):
    (world.repo / "docs" / "phys-protocol.sha256").write_text(f"{HOSTILE}  phys-protocol-v1.md  {HOSTILE}\n")
    (world.clip / "spoken.json").write_text(json.dumps({
        "source": HOSTILE, "model": HOSTILE, "transcript": HOSTILE, "length_m": 0.5, "ball_diameter_mm": None, "mass_kg": None,
        "notes": [HOSTILE], "confidence": HOSTILE, "source_quote_per_field": {"length_m": HOSTILE, "ball_diameter_mm": None, "mass_kg": None},
        "typed_row": HOSTILE, "agreement": {"length_m": {"spoken": 0.5, "typed": 0.5, "abs_diff": 0.0, "pct_diff": 0.0, "tol": 0.001, "within_tol": True}}}))
    world.spend.write_text(json.dumps({"ts": "t", "model": HOSTILE, "usage": None, "cost_usd": 0.1, "note": f"{world.clip}/video.mp4"}) + "\n")
    h = foot(world, {"capture": {"mode": HOSTILE}})
    assert "<script>" not in h and "alert('x')" not in h and "&lt;script&gt;" in h


# ---- spoken notes ----------------------------------------------------------------------------------------------------

def test_spoken_block_absent_without_file(world):
    assert "Spoken notes" not in foot(world)


def test_spoken_block_labelled_and_complete(world):
    (world.clip / "spoken.json").write_text(json.dumps({
        "source": "llm", "model": "muse-wonder-1.0", "transcript": "string length is 50 centimetres", "length_m": 0.5,
        "ball_diameter_mm": None, "mass_kg": 0.06, "notes": ["diameter: not said"], "confidence": 0.9,
        "source_quote_per_field": {"length_m": "length is 50 centimetres", "ball_diameter_mm": None, "mass_kg": "mass of 60 grams"},
        "typed_row": "G1", "agreement": {"length_m": {"spoken": 0.5, "typed": 0.5035, "abs_diff": 0.0035, "pct_diff": 0.695, "tol": 0.001, "within_tol": False},
                                         "mass_kg": {"spoken": 0.06, "typed": 0.0605, "abs_diff": 0.0005, "pct_diff": 0.83, "tol": 0.001, "within_tol": True},
                                         "ball_diameter_mm": {"spoken": None, "typed": 40.0, "within_tol": None, "tol": 1.0, "reason": "not said in the audio"}}}))
    h = foot(world)
    assert "Spoken notes" in h and "speech, not ground truth" in h
    assert "0.5035" in h and "outside" in h and "within" in h and "not said in the audio" in h
    assert "mass of 60 grams" in h and "diameter: not said" in h


def test_spoken_block_survives_unreadable_file(world):
    (world.clip / "spoken.json").write_text("{not json")
    h = foot(world)
    assert "Spoken notes" in h and "unreadable" in h


# ---- wiring ----------------------------------------------------------------------------------------------------------

def test_report_html_includes_footer_when_given(world):
    from test_phys_report_run import traj_from
    t, x, y, _ = pendulum()
    page = report.report_html(traj_from(t, x, y), world.fits, world.choice, scale=SCALE, title="G1", footer="<footer>FOOT</footer>")
    assert "<footer>FOOT</footer>" in page and page.rstrip().endswith("</body></html>")
    assert "<footer" not in report.report_html(traj_from(t, x, y), world.fits, world.choice, scale=SCALE, title="G1")


def test_regenerate_cli_writes_report_with_footer(world, monkeypatch):
    from test_phys_report_run import traj_from
    t, x, y, _ = pendulum()
    out = world.clip / "measure"
    (out / "trajectory.json").write_text(json.dumps(traj_from(t, x, y)))
    (out / "fits.json").write_text(json.dumps({"scale": SCALE, "context": {"capture": {"mode": "glasses-stabilized"}},
                                               "choice": world.choice, "fits": world.fits}))
    monkeypatch.chdir(world.tmp)
    monkeypatch.setattr(report, "REPO", world.repo)
    monkeypatch.setattr(report, "SPEND_PATH", world.spend)
    monkeypatch.setattr(report, "git_state", lambda cwd: GIT)
    report.main([str(out)])
    page = (out / "report.html").read_text()
    assert "Ray-Ban Meta, card-stabilised" in page and "protocol not sealed" in page and "$0.07" in page
