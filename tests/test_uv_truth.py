import json

import numpy as np
import pytest
from PIL import Image

from bw import uv_truth as uv

W, H = 400, 300
CARD = [10, 10, 181, 60]  # 171 px wide -> 0.5 mm/px -> 0.25 mm2/px
RECTS = {"image_size": [W, H], "card": CARD,
         "back": {"left back of hand": [20, 100, 120, 200], "left thumb": [140, 100, 200, 200],
                  "left wrist": [220, 100, 320, 200]},
         "palm": {"left palm": [20, 100, 120, 200], "left thumb": [140, 100, 200, 200],
                  "left wrist": [220, 100, 320, 200]}}
YG = (190, 255, 40)


def photo(path, blob=None, size=40, exif_time=None):
    a = np.zeros((H, W, 3), np.uint8)
    a[10:60, 10:181] = 255  # card
    if blob:
        x, y = blob
        a[y:y + size, x:x + size] = YG
    img = Image.fromarray(a)
    exif = Image.Exif()
    if exif_time:
        exif[0x8769] = {0x9003: exif_time}
    img.save(path, quality=95, exif=exif)


@pytest.fixture
def tpl(tmp_path):
    (tmp_path / "rects.json").write_text(json.dumps(RECTS))
    photo(tmp_path / "cb.jpg", blob=(30, 110), size=4)  # 16 px speck on clean control
    photo(tmp_path / "cp.jpg")
    return uv.calibrate(tmp_path / "cb.jpg", tmp_path / "cp.jpg", tmp_path / "rects.json", tmp_path / "t.json")


def run(tmp_path, back_blob, **kw):
    r = tmp_path / "D01"
    r.mkdir()
    photo(r / "uv_back.jpg", blob=back_blob, **kw)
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


def test_glow_summed_across_photos(tmp_path):
    r = tmp_path / "D01"
    r.mkdir()
    photo(r / "uv_back.jpg", blob=(150, 110))
    photo(r / "uv_palm.jpg", blob=(150, 110))
    t = uv.grade(r, {**RECTS, "control_sha256": "x"}, 20)
    assert t["zones"]["left thumb"]["glow_mm2"] == pytest.approx(800, rel=0.15)


def test_missing_photo_raises_and_writes_nothing(tmp_path, tpl):
    r = run(tmp_path, None)
    (r / "uv_palm.jpg").unlink()
    with pytest.raises(FileNotFoundError, match="uv_palm.jpg"):
        uv.grade(r, tpl, 20)
    assert not (r / "truth.json").exists()


def test_ordering(tmp_path, tpl):
    # 2026-11-01 12:00 Eastern (EDT ended Nov 1 2026 at 02:00, so EST = 17:00Z)
    pred = {"created_utc": "2026-11-01T17:00:00Z"}
    r = run(tmp_path, None, exif_time="2026:11:01 12:05:00")
    (r / "prediction.json").write_text(json.dumps(pred))
    assert uv.grade(r, tpl, 20)["ordering_ok"] is True
    (r / "prediction.json").write_text(json.dumps({"created_utc": "2026-11-01T17:10:00Z"}))
    assert uv.grade(r, tpl, 20)["ordering_ok"] is False
    (tmp_path / "x").mkdir()
    r2 = run(tmp_path / "x", None)  # no EXIF
    (r2 / "prediction.json").write_text(json.dumps(pred))
    assert uv.grade(r2, tpl, 20)["ordering_ok"] is None
