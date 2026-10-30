import numpy as np
import pytest

from bw.phys.calibrate import PRESETS_MM, preset_for, scale_from_manual, scale_from_reference


def test_presets():
    assert PRESETS_MM["credit card"] == 85.6
    assert PRESETS_MM["a4 paper"] == 297.0
    assert PRESETS_MM["us letter"] == 279.4
    assert PRESETS_MM["30 cm ruler"] == 300.0
    assert preset_for("a credit card") == 85.6
    assert preset_for("blue ruler") == 300.0
    assert preset_for("red ball") is None


def test_scale_from_credit_card_box():
    widths = np.random.default_rng(1).normal(214.0, 1.0, 80)  # 85.6 mm over ~214 px
    s = scale_from_reference(widths, 85.6)
    assert s["m_per_px"] == pytest.approx(0.0856 / 214.0, rel=0.005)
    assert 0.001 < s["rel_unc"] < 0.02
    assert s["source"] == "reference"


def test_scale_uncertainty_grows_with_spread():
    tight = scale_from_reference([200, 201, 199, 200], 85.6)["rel_unc"]
    loose = scale_from_reference([200, 230, 170, 200], 85.6)["rel_unc"]
    assert loose > tight


def test_manual_scale_is_mm_per_px():
    s = scale_from_manual(0.4, rel_unc=0.02)
    assert s["m_per_px"] == pytest.approx(0.0004)
    assert s["rel_unc"] == 0.02 and s["source"] == "manual"


def test_bad_inputs():
    with pytest.raises(ValueError):
        scale_from_reference([], 85.6)
    with pytest.raises(ValueError):
        scale_from_manual(-1)
