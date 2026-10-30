import numpy as np
import pytest

from bw.phys.fit import MODELS, fit_all, predict_pendulum_period
from phys_synth import G, free_fall, pendulum, spring


def by_name(fits):
    return {f["model"]: f for f in fits}


def derived(fit, name):
    return fit["derived"][name]["value"]


def test_model_list():
    assert MODELS == ["free_fall", "damped_pendulum", "damped_spring", "projectile", "incline_slide"]


def test_pendulum_recovers_g_T_tau():
    t, x, y, T = pendulum(L=0.5, tau=5.0)
    fits = by_name(fit_all(t, x, y, length_m=0.5))
    p = fits["damped_pendulum"]
    assert derived(p, "g") == pytest.approx(G, rel=0.03)
    assert derived(p, "T") == pytest.approx(T, rel=0.05)
    assert derived(p, "tau") == pytest.approx(5.0, rel=0.05)
    assert p["derived"]["g"]["se"] > 0
    assert len(p["residual_x"]) == len(t)
    assert p["rms"] < 0.002


def test_pendulum_beats_free_fall_and_incline():
    t, x, y, _ = pendulum()
    fits = by_name(fit_all(t, x, y, length_m=0.5))
    assert fits["damped_pendulum"]["aic"] < fits["free_fall"]["aic"] - 50
    assert fits["damped_pendulum"]["aic"] < fits["incline_slide"]["aic"] - 50


def test_free_fall_recovers_g_and_wins():
    t, x, y = free_fall()
    fits = by_name(fit_all(t, x, y))
    assert derived(fits["free_fall"], "g") == pytest.approx(G, rel=0.03)
    assert min(fits.values(), key=lambda f: f["aic"])["model"] == "free_fall"


def test_scale_uncertainty_widens_g_se():
    t, x, y = free_fall()
    tight = by_name(fit_all(t, x, y, scale_rel_unc=0.0))["free_fall"]["derived"]["g"]["se"]
    wide = by_name(fit_all(t, x, y, scale_rel_unc=0.05))["free_fall"]["derived"]["g"]["se"]
    assert wide > tight and wide >= 0.05 * G * 0.9


def test_spring_recovers_T_tau_and_k():
    t, x, y = spring(T=0.8, tau=3.0)
    s = by_name(fit_all(t, x, y, mass_kg=0.25))["damped_spring"]
    assert derived(s, "T") == pytest.approx(0.8, rel=0.05)
    assert derived(s, "tau") == pytest.approx(3.0, rel=0.05)
    w0sq = (2 * np.pi / 0.8) ** 2 + 1 / 3.0**2
    assert derived(s, "k") == pytest.approx(0.25 * w0sq, rel=0.05)


def test_pendulum_without_length_reports_length_from_standard_g():
    t, x, y, _ = pendulum(L=0.5)
    p = by_name(fit_all(t, x, y))["damped_pendulum"]
    assert "g" not in p["derived"]
    assert derived(p, "L_if_g_9.81") == pytest.approx(0.5, rel=0.03)


def test_held_out_period_prediction_within_2pct():
    t, x, y, _ = pendulum(L=0.5)
    g_fit = derived(by_name(fit_all(t, x, y, length_m=0.5))["damped_pendulum"], "g")
    t2, x2, y2, T2 = pendulum(L=0.8, seed=11)
    held = derived(by_name(fit_all(t2, x2, y2, length_m=0.8))["damped_pendulum"], "T")
    assert predict_pendulum_period(0.8, g_fit) == pytest.approx(held, rel=0.02)
    assert predict_pendulum_period(0.8, G) == pytest.approx(2 * np.pi * np.sqrt(0.8 / G))


def test_projectile_and_incline_fit_run():
    rng = np.random.default_rng(3)
    t = np.arange(0, 0.8, 1 / 60)
    nx, ny = rng.normal(0, 0.0005, (2, t.size))
    x = 0.2 + 1.5 * t + nx
    y = 0.1 - 2.0 * t + G * t**2 / 2 + ny
    f = by_name(fit_all(t, x, y))
    assert derived(f["projectile"], "g") == pytest.approx(G, rel=0.03)
    assert min(f.values(), key=lambda f: f["aic"])["model"] == "projectile"
    s = 0.5 * 1.2 * t**2  # slide down a ~29 deg incline: a = 1.2 m/s^2 along the line
    fits = by_name(fit_all(t, 0.1 + s * np.cos(0.5) + nx, 0.2 + s * np.sin(0.5) + ny))
    assert derived(fits["incline_slide"], "a") == pytest.approx(1.2, rel=0.03)
    assert min(fits.values(), key=lambda f: f["aic"])["model"] == "incline_slide"
