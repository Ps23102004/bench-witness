import json
import subprocess

import pytest

from bw.predict import predict
from bw.zone_gate import PRIOR, ZONES, markdown, predicted, scoreboard

CLEAN = {z: "clean" for z in ZONES}


@pytest.fixture
def root(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for k, v in (("user.email", "t@t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(tmp_path), "config", k, v], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    (tmp_path / "runs").mkdir()
    return tmp_path / "runs"


def photos(rd, ordering=True):
    """UV photos with an EXIF time after the seal (True), long before it (False) or no EXIF (None); zone_gate recomputes ordering."""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    from PIL import Image
    when = datetime.now(ZoneInfo("America/New_York")) + timedelta(hours=1) if ordering else datetime(2000, 1, 1)
    for n in ("uv_back.jpg", "uv_palm.jpg"):
        ex = Image.Exif()
        if ordering is not None:
            ex.get_ifd(0x8769)[0x9003] = when.strftime("%Y:%m:%d %H:%M:%S")
        Image.new("RGB", (8, 8)).save(rd / n, exif=ex)


def _run(root, name, truth_hit, pred, thr=10.0, ordering_ok=True, **truth):
    """Findings sealed by predict (git commit), then UV photos and the truth graded after."""
    rd = root / name
    rd.mkdir()
    f = [{"panel": z, "condition": c, "confidence": 0.9, "t_s": None, "evidence": ""} for z, c in pred.items()]
    (rd / "findings.contact_crops.json").write_text(json.dumps({"findings": f}))
    predict(rd)
    photos(rd, ordering_ok)
    t = {"ordering_ok": ordering_ok, "exposure_ok": True, "threshold": {"glow_mm2": thr},
         "zones": {z: {"contaminated": z in truth_hit} for z in ZONES}, **truth}
    (rd / "truth.json").write_text(json.dumps(t))
    return rd


def test_predicted_fails_closed():
    p = predicted([{"panel": "left wrist", "condition": "clean", "confidence": 0.3},
                   {"panel": "right wrist", "condition": "clean", "confidence": 0.9},
                   {"panel": "right wrist", "condition": "contaminated", "confidence": 0.9}])
    assert p["left wrist"] == "unverifiable" and p["right wrist"] == "unverifiable" and p["left palm"] == "unverifiable"


def test_scoreboard_math(root):
    # run 1: thumb hit predicted; run 2: palm hit missed (false clean); run 3 broken ordering
    r1 = _run(root, "D01", {"left thumb"}, {**CLEAN, "left thumb": "contaminated"})
    r2 = _run(root, "D02", {"right palm"}, CLEAN)
    r3 = _run(root, "D03", {"left wrist"}, CLEAN, ordering_ok=False)
    sb = scoreboard([r1, r2, r3], arms=("contact_crops",), expected=("D01", "D02", "D03"))
    p = sb["arms"]["contact_crops"]
    assert sb["unverifiable_runs"] == {"D03": "ordering"}
    assert (p["n_zones"], p["correct"], p["tp"], p["fn"], p["false_clean"]) == (24, 15, 1, 9, 1)
    # prior on verifiable runs only: D01, D02 both wrists and the real hit wrong (5 of 8 right); D03 left out
    assert (sb["arms"][PRIOR]["n_zones"], sb["arms"][PRIOR]["correct"]) == (16, 10)
    assert sb["claims"]["A_zero_false_clean"] is False and sb["pass"] is False
    assert "UNVERIFIABLE runs" in markdown(sb) and "D03 (ordering)" in markdown(sb)


def test_unchecked_ordering_or_bad_exposure_is_unverifiable(root):
    r1 = _run(root, "D01", set(), CLEAN, ordering_ok=None)  # EXIF stripped: fail closed
    r2 = _run(root, "D02", set(), CLEAN, exposure_ok=False)
    sb = scoreboard([r1, r2], arms=("contact_crops",), expected=("D01", "D02"))
    assert sb["unverifiable_runs"] == {"D01": "ordering", "D02": "exposure"} and sb["arms"]["contact_crops"]["correct"] == 0


def test_scores_the_sealed_blob_and_flags_tamper(root, monkeypatch):
    _run(root, "D01", {"left thumb"}, {**CLEAN, "left thumb": "contaminated"})
    r2 = _run(root, "D02", {"left thumb"}, CLEAN)
    f = [{"panel": z, "condition": "contaminated" if z == "left thumb" else "clean", "confidence": 0.9} for z in ZONES]
    (r2 / "findings.contact_crops.json").write_text(json.dumps({"findings": f}))  # rewritten after the light
    monkeypatch.chdir(root.parent)  # repo root, relative run dirs
    sb = scoreboard(["runs/D01", "runs/D02"], arms=("contact_crops",), expected=("D01", "D02"))
    assert sb["unverifiable_runs"] == {"D02": "tamper"} and sb["tampered_arms"] == {"D02": ["contact_crops"]}
    assert sb["arms"]["contact_crops"]["correct"] == 8 and sb["arms"]["contact_crops"]["false_clean"] == 0


def test_one_truth_threshold(root):
    r1 = _run(root, "D01", set(), CLEAN)
    assert "Truth threshold (every verifiable run): 10.0 mm2" in markdown(scoreboard([r1], arms=("contact_crops",), expected=("D01",)))
    r2 = _run(root, "D02", set(), CLEAN, thr=50.0)
    with pytest.raises(SystemExit, match="different truth thresholds"):
        scoreboard([r1, r2], arms=("contact_crops",), expected=("D01", "D02"))


def test_drift_controls(root):
    dirs = [_run(root, f"D{i:02d}", set(), CLEAN) for i in range(1, 10)]  # D01..D09 done, D10+ not filmed yet
    (root / "controls").mkdir()
    (root / "controls" / "after_D04.json").write_text(json.dumps({"zones": {z: 50.0 if z == "left palm" else 0.0 for z in ZONES}, "pass": False}))
    sb = scoreboard(dirs, arms=("contact_crops",))
    want = {f"D{i:02d}": "drift" for i in range(1, 9)}  # failed after_D04; missing after_D08 with D09 filmed; after_D12 not due
    assert {k: v for k, v in sb["unverifiable_runs"].items() if v == "drift"} == want
    assert sb["unverifiable_runs"]["D10"] == "missing" and "D09" not in sb["unverifiable_runs"]


def test_fixed_run_list_and_retakes(root):
    r1 = _run(root, "D01", set(), CLEAN)
    sb = scoreboard([r1], arms=("contact_crops",))
    assert sb["n_runs"] == 14 and sb["arms"]["contact_crops"]["n_zones"] == 112 and len(sb["unverifiable_runs"]) == 13
    stray = root / "D09b"
    stray.mkdir()
    with pytest.raises(SystemExit, match="D09b"):
        scoreboard([r1, stray], arms=("contact_crops",))
    (root / "retakes.txt").write_text("D09b\n")
    assert scoreboard([r1, stray], arms=("contact_crops",))["n_runs"] == 14


def test_secondary_arm_sealed_after_the_light_is_not_scored(root):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    from bw.predict import seal_secondary
    from bw import predict as pr
    rd = _run(root, "D01", {"left thumb"}, {**CLEAN, "left thumb": "contaminated"})
    f = [{"panel": z, "condition": "clean", "confidence": 0.9} for z in ZONES]
    (rd / "findings.whole_video.json").write_text(json.dumps({"findings": f}))
    late = (datetime.now(ZoneInfo("America/New_York")) + timedelta(hours=2)).isoformat()
    for n in ("uv_back.jpg", "uv_palm.jpg"):  # seal_secondary refuses with photos present; hide them for this commit
        (rd / n).rename(rd / f"{n}.x")
    subprocess.run(["git", "-C", str(rd), "add", "-f", "findings.whole_video.json"], check=True)
    subprocess.run(["git", "-C", str(rd), "commit", "-q", "-m", "predict: D01 secondary", "--", "findings.whole_video.json"], check=True,
                   env={**__import__("os").environ, "GIT_COMMITTER_DATE": late})
    for n in ("uv_back.jpg", "uv_palm.jpg"):
        (rd / f"{n}.x").rename(rd / n)
    sb = scoreboard([rd], arms=("contact_crops", "whole_video"), expected=("D01",))
    assert sb["unverifiable_runs"] == {} and sb["tampered_arms"] == {"D01": ["whole_video"]}
    assert sb["arms"]["whole_video"]["correct"] == 0 and sb["arms"]["contact_crops"]["correct"] == 8


def test_primary_findings_must_match_the_sealed_prediction(root):
    rd = _run(root, "D01", set(), CLEAN)
    f = [{"panel": z, "condition": "contaminated", "confidence": 0.9} for z in ZONES]
    (rd / "findings.contact_crops.json").write_text(json.dumps({"findings": f}))  # re-committed under a predict: message
    subprocess.run(["git", "-C", str(rd), "commit", "-q", "-m", "predict: D01 secondary", "--", "findings.contact_crops.json"], check=True)
    sb = scoreboard([rd], arms=("contact_crops",), expected=("D01",))
    assert sb["unverifiable_runs"] == {"D01": "tamper"}


def test_exposure_mismatch_is_not_hidden_by_a_missing_value():
    from bw.uv_truth import exposure_ok
    photos_ = {"back": {"ExposureTime": 0.5, "ISO": 100}, "palm": {"ExposureTime": 0.01, "ISO": None}}
    controls = {"back": {"ExposureTime": 0.01, "ISO": 100}, "palm": {"ExposureTime": 0.01, "ISO": 100}}
    assert exposure_ok(photos_, controls) is False
    assert exposure_ok({"back": {"ExposureTime": 0.01, "ISO": None}}, controls) is None
