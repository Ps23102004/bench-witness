import json
import os
import subprocess

import numpy as np
import pytest
from PIL import Image

from bw import uv_truth as uv

W, H = 400, 300
CARD = [10, 10, 181, 60]  # 171 px wide -> 0.5 mm/px -> 0.25 mm2/px
L = {"thumb": [140, 70, 200, 170], "wrist": [220, 70, 320, 170]}  # left row y 70..170, right row y 180..280
R = {k: [x1, 180, x2, 280] for k, (x1, _, x2, _) in L.items()}
RECTS = {"image_size": [W, H], "card": CARD,
         "back": {"left back of hand": [20, 70, 120, 170], "left thumb": L["thumb"], "left wrist": L["wrist"],
                  "right back of hand": [20, 180, 120, 280], "right thumb": R["thumb"], "right wrist": R["wrist"]},
         "palm": {"left palm": [20, 70, 120, 170], "left thumb": L["thumb"], "left wrist": L["wrist"],
                  "right palm": [20, 180, 120, 280], "right thumb": R["thumb"], "right wrist": R["wrist"]}}
YG = (210, 165, 30)  # mustard yellow in room light (visible-tracer default)


def photo(path, blob=None, size=40, exif_time=None, orient=None, exposure=None):
    a = np.zeros((H, W, 3), np.uint8)
    a[10:60, 10:181] = 255  # card
    if blob:
        x, y = blob
        a[y:y + size, x:x + size] = YG
    img = Image.fromarray(a)
    exif = Image.Exif()
    ifd = {}
    if exif_time:
        ifd[0x9003] = exif_time
    if exposure:
        ifd[0x829A], ifd[0x8827] = exposure  # (ExposureTime s, ISO)
    if ifd:
        exif[0x8769] = ifd
    if orient:
        exif[0x0112] = orient
    img.save(path, quality=95, exif=exif)


def seal(run_dir, when):
    """git repo in run_dir with a `predict: <run> ` commit of prediction.json at committer time `when`."""
    (run_dir / "prediction.json").write_text("{}")
    env = {**os.environ, "GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when}
    g = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], cwd=run_dir, check=True)
    subprocess.run(g + ["add", "prediction.json"], cwd=run_dir, check=True)
    subprocess.run(g + ["commit", "-q", "-m", f"predict: {run_dir.name} wonder"], cwd=run_dir, check=True, env=env)


@pytest.fixture
def tpl(tmp_path):
    (tmp_path / "rects.json").write_text(json.dumps(RECTS))
    photo(tmp_path / "cb.jpg", blob=(30, 110), size=4)  # 16 px speck on clean control
    photo(tmp_path / "cp.jpg")
    return uv.calibrate(tmp_path / "cb.jpg", tmp_path / "cp.jpg", tmp_path / "rects.json", tmp_path / "t.json")


def run(tmp_path, back_blob, size=40, **kw):
    r = tmp_path / "D01"
    r.mkdir()
    photo(r / "uv_back.jpg", blob=back_blob, size=size, **kw)
    photo(r / "uv_palm.jpg", **kw)
    return r


def test_calibrate_false_glow(tpl):
    assert 2 < tpl["false_glow_mm2"] < 6  # ~16 px * 0.25
    assert tpl["suggested_threshold_mm2"] == pytest.approx(3 * tpl["false_glow_mm2"])


def test_blob_zone_contaminated_others_clean(tmp_path, tpl):
    t = uv.grade(run(tmp_path, (240, 120)), tpl, 20)  # 1600 px * 0.25 = 400 mm2, in left wrist (back photo)
    z = t["zones"]
    assert z["left wrist"]["contaminated"] and z["left wrist"]["glow_mm2"] == pytest.approx(400, rel=0.15)
    assert not z["left back of hand"]["contaminated"] and not z["left thumb"]["contaminated"]
    assert (tmp_path / "D01" / "truth.json").exists() and t["ordering_ok"] is None


def test_glow_summed_across_photos(tmp_path, tpl):
    r = tmp_path / "D01"
    r.mkdir()
    photo(r / "uv_back.jpg", blob=(150, 110))
    photo(r / "uv_palm.jpg", blob=(150, 110))
    t = uv.grade(r, tpl, 20)
    assert t["zones"]["left thumb"]["glow_mm2"] == pytest.approx(800, rel=0.15)


def test_missing_photo_raises_and_writes_nothing(tmp_path, tpl):
    r = run(tmp_path, None)
    (r / "uv_palm.jpg").unlink()
    with pytest.raises(FileNotFoundError, match="uv_palm.jpg"):
        uv.grade(r, tpl, 20)
    assert not (r / "truth.json").exists()


def test_ordering_uses_sealing_commit_time(tmp_path, tpl, capsys):
    # 2026-11-01 12:00 Eastern (EDT ended Nov 1 2026 at 02:00, so EST = 17:00Z)
    r = run(tmp_path, None, exif_time="2026:11:01 12:05:00")
    (r / "prediction.json").write_text(json.dumps({"created_utc": "2026-11-01T17:00:00Z"}))
    assert uv.grade(r, tpl, 20)["ordering_ok"] is None  # written but never committed: not sealed
    assert "WARNING" in capsys.readouterr().err
    seal(r, "2026-11-01T17:00:00Z")
    assert uv.grade(r, tpl, 20)["ordering_ok"] is True
    (tmp_path / "x").mkdir()
    r2 = run(tmp_path / "x", None, exif_time="2026:11:01 12:05:00")
    seal(r2, "2026-11-01T17:10:00Z")  # committed after the photos
    assert uv.grade(r2, tpl, 20)["ordering_ok"] is False
    (tmp_path / "y").mkdir()
    r3 = run(tmp_path / "y", None)  # no EXIF
    seal(r3, "2026-11-01T17:00:00Z")
    assert uv.grade(r3, tpl, 20)["ordering_ok"] is None


def test_heavy_coverage_uses_control_baseline(tmp_path, tpl):
    t = uv.grade(run(tmp_path, (222, 72), size=95), tpl, 20)  # 9025 px, 90% of the 100x100 left wrist
    assert t["zones"]["left wrist"]["glow_mm2"] == pytest.approx(9025 * 0.25, rel=0.05)
    with pytest.raises(ValueError, match="baseline"):
        uv.grade(tmp_path / "D01", {**tpl, "control_v_median": {}}, 20)


def test_zone_keys_must_equal_pack(tmp_path, tpl):
    back = {("left Wrist" if k == "left wrist" else k): v for k, v in RECTS["back"].items()}
    bad = {**RECTS, "back": back, "palm": {k: v for k, v in RECTS["palm"].items() if k != "left wrist"}}
    (tmp_path / "bad.json").write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="extra \\['left Wrist'\\]"):
        uv.calibrate(tmp_path / "cb.jpg", tmp_path / "cp.jpg", tmp_path / "bad.json", tmp_path / "t2.json")
    with pytest.raises(ValueError, match="missing \\['right wrist'\\]"):
        uv.grade(run(tmp_path, None), {**tpl, "palm": {k: v for k, v in tpl["palm"].items() if k != "right wrist"},
                                       "back": {k: v for k, v in tpl["back"].items() if k != "right wrist"}}, 20)


def test_orientation_change_raises(tmp_path, tpl):
    r = run(tmp_path, None, orient=3)  # 180 deg: same size, would silently swap hands
    with pytest.raises(ValueError, match="Orientation 3 != control 1"):
        uv.grade(r, tpl, 20)
    assert not (r / "truth.json").exists()


def test_exposure_recorded_and_flagged(tmp_path):
    (tmp_path / "rects.json").write_text(json.dumps(RECTS))
    photo(tmp_path / "cb.jpg", exposure=(0.01, 100))
    photo(tmp_path / "cp.jpg", exposure=(0.01, 100))
    tpl = uv.calibrate(tmp_path / "cb.jpg", tmp_path / "cp.jpg", tmp_path / "rects.json", tmp_path / "t.json")
    r = run(tmp_path, None, exposure=(0.012, 125))
    t = uv.grade(r, tpl, 20)
    assert t["exposure_ok"] is True and t["exposure"]["back"] == {"exposure_time": pytest.approx(0.012), "iso": 125}
    photo(r / "uv_palm.jpg", exposure=(1.0, 100))  # Night mode: 100x longer
    assert json.loads((r / "truth.json").read_text())["exposure_ok"] is True
    assert uv.grade(r, tpl, 20)["exposure_ok"] is False


def test_control_drift_file(tmp_path, tpl):
    photo(tmp_path / "kb.jpg")
    photo(tmp_path / "kp.jpg")
    assert uv.control(tmp_path / "kb.jpg", tmp_path / "kp.jpg", tpl, 20, "D04", tmp_path / "c")["pass"] is True
    photo(tmp_path / "kb.jpg", blob=(240, 120))  # residue on the stand/hands
    r = uv.control(tmp_path / "kb.jpg", tmp_path / "kp.jpg", tpl, 20, "D08", tmp_path / "c")
    saved = json.loads((tmp_path / "c" / "after_D08.json").read_text())
    assert r["pass"] is False and saved["pass"] is False and saved["zones"]["left wrist"] > 20


def test_threshold_from_sealed_protocol(tmp_path):
    p = tmp_path / "proto.md"
    p.write_text("- A zone is contaminated when glow area >= `<<FILL threshold mm2>>` mm2, set from controls\n")
    assert uv.protocol_threshold(p) is None and uv.resolve_threshold(7.5, p) == 7.5
    with pytest.raises(ValueError, match="no threshold"):
        uv.resolve_threshold(None, p)
    p.write_text("- A zone is contaminated when glow area >= `12.5` mm², set from controls\n")
    assert uv.resolve_threshold(None, p) == 12.5 and uv.resolve_threshold(12.5, p) == 12.5
    with pytest.raises(ValueError, match="differs"):
        uv.resolve_threshold(20, p)


def test_visible_yellow_tracer_not_skin():
    """Room-light default: mustard / highlighter yellow counts; light and dark skin tones and a white glove do not."""
    from bw.uv_truth import DEFAULT_PARAMS, glow_mask
    px = np.array([[[205, 160, 30], [235, 225, 60],      # mustard, highlighter yellow
                    [224, 180, 150], [120, 80, 55], [70, 45, 30], [245, 245, 240]]], np.uint8)  # skin tones, white glove
    assert glow_mask(px, DEFAULT_PARAMS, base_v=0.5).tolist() == [[True, True, False, False, False, False]]
