import numpy as np
import pytest

from bw.phys.calibrate import scale_from_reference
from bw.phys.fit import fit_all
from bw.phys.stabilize import CardLost, stabilize_card
from phys_synth import G, handheld, pendulum

L = 0.5
HEAD = dict(walk_px=12.0, zoom=0.05)  # simulated head motion: random-walk shift 12 px per frame and +-5% zoom per frame


def g_stabilised(traj, **kw):
    s = stabilize_card(traj, 85.6, **kw)
    return fit_all(np.array(s["t_s"]), np.array(s["x_m"]), np.array(s["y_m"]), length_m=L)[1]["derived"]["g"]["value"], s


def g_unstabilised(traj):
    sc = scale_from_reference(traj["reference"]["width_px"], 85.6)  # tripod behaviour: one median card width for the whole clip
    m = sc["m_per_px"]
    return fit_all(np.array(traj["t_s"]), np.array(traj["cx"]) * m, np.array(traj["cy"]) * m, length_m=L)[1]["derived"]["g"]["value"]


@pytest.mark.parametrize("seed", range(1, 6))
def test_head_motion_recovered_within_3pct_and_unstabilised_is_3x_worse(seed):
    t, x, y, _ = pendulum(L=L, seconds=12.0)
    traj = handheld(t, x, y, seed=seed, **HEAD)
    g, s = g_stabilised(traj)
    e_stab, e_raw = abs(g - G) / G, abs(g_unstabilised(traj) - G) / G
    assert e_stab < 0.03
    assert e_raw >= 3 * e_stab, (e_raw, e_stab)
    assert s["card_frames_found_pct"] == 100.0
    assert 5 < s["max_card_scale_change_pct"] < 12  # +-5% zoom per frame


def test_three_frame_dropout_is_interpolated_longer_is_missing():
    t, x, y, _ = pendulum(L=L, seconds=12.0)
    s = stabilize_card(handheld(t, x, y, drop={100, 101, 102}, **HEAD), 85.6)
    assert s["n_interpolated"] == 3 and s["n_missing"] == 0 and len(s["t_s"]) == len(t)
    assert s["card_frames_found_pct"] == pytest.approx(100 * (len(t) - 3) / len(t))
    s = stabilize_card(handheld(t, x, y, drop={100, 101, 102, 103}, **HEAD), 85.6)
    assert s["n_interpolated"] == 0 and s["n_missing"] == 4 and len(s["t_s"]) == len(t) - 4  # 4 frames: marked missing, not invented
    assert 100 / 30 not in np.round(s["t_s"], 6)


def test_card_found_in_half_the_frames_raises():
    t, x, y, _ = pendulum(L=L, seconds=12.0)
    odd = {k for k in range(len(t)) if k % 8 < 4}  # 4-frame holes: nothing can be interpolated, 50% visible
    with pytest.raises(CardLost, match=r"card found in 50%.*at least 70%"):
        stabilize_card(handheld(t, x, y, drop=odd, **HEAD), 85.6)


def test_no_reference_raises():
    t, x, y, _ = pendulum(L=L)
    traj = handheld(t, x, y)
    traj["reference"] = None
    with pytest.raises(CardLost, match="reference"):
        stabilize_card(traj, 85.6)


def test_reference_width_mm_sets_the_scale():
    t, x, y, _ = pendulum(L=L, seconds=12.0)
    traj = handheld(t, x, y, **HEAD)
    a, b = stabilize_card(traj, 85.6), stabilize_card(traj, 2 * 85.6)
    assert b["x_m"][5] / a["x_m"][5] == pytest.approx(2.0)


def test_median_filter_removes_a_one_frame_card_box_glitch():
    t, x, y, _ = pendulum(L=L, seconds=12.0)
    clean = handheld(t, x, y)
    bad = handheld(t, x, y)
    bad["reference"]["cx"][60] += 80  # one wild box
    d = np.abs(np.array(stabilize_card(bad, 85.6)["x_m"]) - np.array(stabilize_card(clean, 85.6)["x_m"]))
    assert d[60] < 0.002  # 80 px would be ~0.05 m of fake ball motion


def test_small_roll_error_stays_under_5pct_for_2_degrees():
    # Roll is not removed: the ball-card offset rotates with the head. The ball hangs 0.15 m from the card here.
    t, x, y, _ = pendulum(L=L, seconds=12.0)
    g, _ = g_stabilised(handheld(t, x, y, roll_deg=2.0, **HEAD))
    assert abs(g - G) / G < 0.05


def test_stabilised_trajectory_is_a_pixel_equivalent_for_the_report():
    t, x, y, _ = pendulum(L=L, seconds=12.0)
    s = stabilize_card(handheld(t, x, y, **HEAD), 85.6)
    assert s["scale"]["source"] == "reference-stabilized"
    assert np.allclose(np.array(s["cx"]) * s["scale"]["m_per_px"] - np.array(s["x_m"]), np.array(s["cx"])[0] * s["scale"]["m_per_px"] - s["x_m"][0], atol=1e-9)
