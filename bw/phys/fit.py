"""Candidate physical models fitted to a calibrated trajectory (t s, x m, y m; y grows downward like the image).

Every model explains BOTH coordinates, so residual RMS and AIC are comparable across models."""
import numpy as np
from scipy.optimize import curve_fit
from scipy.signal import lombscargle

MODELS = ["free_fall", "damped_pendulum", "damped_spring", "projectile", "incline_slide"]
G_STD = 9.80665


def predict_pendulum_period(L, g):
    """Small-angle period 2 pi sqrt(L/g), seconds."""
    return float(2 * np.pi * np.sqrt(L / g))


def _w0sq(T, gamma):
    return (2 * np.pi / T) ** 2 + gamma**2  # undamped angular frequency squared from the damped fit


def _osc(ax):
    """Damped oscillation on axis ax (0=x, 1=y); the other axis is a constant. p = A, gamma, T, phi, c, c_other."""
    def f(t, A, gamma, T, phi, c, co):
        osc = A * np.exp(-gamma * t) * np.cos(2 * np.pi * t / T + phi) + c
        return np.concatenate([osc, np.full_like(t, co)] if ax == 0 else [np.full_like(t, co), osc])
    return f


def _free_fall(t, x0, y0, v0, g):
    return np.concatenate([np.full_like(t, x0), y0 + v0 * t + g * t**2 / 2])


def _projectile(t, x0, vx, y0, vy, g):
    return np.concatenate([x0 + vx * t, y0 + vy * t + g * t**2 / 2])


def _incline(t, x0, y0, theta, v0, a):
    s = v0 * t + a * t**2 / 2
    return np.concatenate([x0 + s * np.cos(theta), y0 + s * np.sin(theta)])


def _se_of(fn, p, pcov):
    """Standard error of fn(p) by first-order propagation through the fit covariance (central differences)."""
    p = np.asarray(p, float)
    grad = np.zeros_like(p)
    for i in range(len(p)):
        h = 1e-6 * max(abs(p[i]), 1e-3)
        up, dn = p.copy(), p.copy()
        up[i] += h
        dn[i] -= h
        grad[i] = (fn(up) - fn(dn)) / (2 * h)
    if not np.all(np.isfinite(grad)) or not np.all(np.isfinite(pcov)):
        return float("nan")
    return float(np.sqrt(max(grad @ pcov @ grad, 0.0)))


def _fit(name, f, p0, names, t, x, y, bounds=(-np.inf, np.inf)):
    tt, yy = np.concatenate([t, t]), np.concatenate([x, y])
    popt, pcov = curve_fit(lambda _, *p: f(t, *p), tt, yy, p0=p0, bounds=bounds, maxfev=20000)
    res = yy - f(t, *popt)
    n, k = len(yy), len(popt)
    rss = float(res @ res)
    se = np.sqrt(np.clip(np.diag(pcov), 0, None))
    return {"model": name, "k": k, "n": len(t), "rss": rss, "rms": float(np.sqrt(rss / n)),
            "aic": float(n * np.log(max(rss / n, 1e-300)) + 2 * k),
            "params": {nm: float(v) for nm, v in zip(names, popt)}, "se": {nm: float(v) for nm, v in zip(names, se)},
            "residual_x": res[: len(t)].tolist(), "residual_y": res[len(t):].tolist(),
            "_popt": popt, "_pcov": pcov, "derived": {}, "prior": 0}


def _derive(fit, name, unit, fn, scale_unc=0.0):
    """Add a derived quantity with SE from the covariance, widened by the calibration scale uncertainty if it is a length."""
    v = float(fn(fit["_popt"]))
    se = float(np.hypot(_se_of(fn, fit["_popt"], fit["_pcov"]), abs(v) * scale_unc))
    fit["derived"][name] = {"value": v, "se": se, "unit": unit}


def _period_guess(t, s):
    """Dominant period of s(t) by Lomb-Scargle (works for the uneven sampling left by long gaps)."""
    dt = np.median(np.diff(t))
    periods = np.geomspace(3 * dt, max(t[-1] - t[0], 6 * dt), 3000)
    power = lombscargle(t, s - s.mean(), 2 * np.pi / periods)
    return float(periods[int(np.argmax(power))])


def _fit_osc(t, x, y, ax):
    s, other = (x, y)[ax], (y, x)[ax]
    span, dt = t[-1] - t[0], np.median(np.diff(t))
    T0, A0 = _period_guess(t, s), max(float(np.ptp(s)) / 2, 1e-9)
    best = None
    for phi0 in (0.0, np.pi / 2, np.pi, 3 * np.pi / 2):
        for gamma0 in (0.5 / span, 3.0 / span):
            try:
                r = _fit("osc", _osc(ax), [A0, gamma0, T0, phi0, float(s.mean()), float(other.mean())],
                         ["A", "gamma", "T", "phi", "c", "c_other"], t, x, y,
                         bounds=([0, 0, 2 * dt, -4 * np.pi, -np.inf, -np.inf], [np.inf, np.inf, 2 * span, 4 * np.pi, np.inf, np.inf]))
            except RuntimeError:
                continue
            if best is None or r["rss"] < best["rss"]:
                best = r
    if best is None:
        raise RuntimeError("oscillation fit did not converge; trajectory may not be periodic")
    return best


def fit_all(t, x, y, *, length_m=None, mass_kg=None, scale_rel_unc=0.0):
    """Fit every model in MODELS. Returns a list of fit dicts (params, se, rms, aic, delta_aic, residual_x/y, derived, prior).

    derived holds the physical headline numbers with SEs: g (free_fall, projectile, pendulum if length_m), T and tau
    (oscillators), k (spring if mass_kg), a (incline), L_if_g_9.81 (pendulum without a length). `prior` breaks AIC ties
    between the two oscillator models: swinging along x reads as a pendulum, bobbing along y as a spring."""
    t0 = np.asarray(t, float)
    t, x, y = t0 - t0[0], np.asarray(x, float), np.asarray(y, float)
    u = scale_rel_unc
    fits = {}

    ff = _fit("free_fall", _free_fall, [x.mean(), y[0], 0.0, G_STD], ["x0", "y0", "v0", "g"], t, x, y)
    _derive(ff, "g", "m/s^2", lambda p: p[3], u)
    fits["free_fall"] = ff

    pr = _fit("projectile", _projectile, [x[0], 0.0, y[0], 0.0, G_STD], ["x0", "vx", "y0", "vy0", "g"], t, x, y)
    _derive(pr, "g", "m/s^2", lambda p: p[4], u)
    _derive(pr, "vx", "m/s", lambda p: p[1], u)
    fits["projectile"] = pr

    th0 = float(np.arctan2(y[-1] - y[0], x[-1] - x[0]))
    c2, c1, _ = np.polyfit(t, (x - x[0]) * np.cos(th0) + (y - y[0]) * np.sin(th0), 2)
    inc = _fit("incline_slide", _incline, [x[0], y[0], th0, c1, 2 * c2], ["x0", "y0", "theta", "v0", "a"], t, x, y)
    _derive(inc, "a", "m/s^2", lambda p: p[4], u)
    _derive(inc, "theta_deg", "deg", lambda p: np.degrees(p[2]))
    # frictionless incline filmed side-on: a = g sin(theta); an upper bound on g with friction, not a measurement
    _derive(inc, "g_if_frictionless", "m/s^2", lambda p: p[4] / np.sin(abs(p[2])) if np.sin(p[2]) else np.nan, u)
    fits["incline_slide"] = inc

    ax = 0 if np.ptp(x) >= np.ptp(y) else 1
    base = _fit_osc(t, x, y, ax)
    for name, prior in (("damped_pendulum", ax), ("damped_spring", 1 - ax)):
        f = {**base, "model": name, "prior": prior, "derived": {}}
        _derive(f, "T", "s", lambda p: p[2])
        _derive(f, "tau", "s", lambda p: 1 / p[1] if p[1] > 0 else np.inf)
        _derive(f, "A", "m", lambda p: p[0], u)
        fits[name] = f
    p, sp = fits["damped_pendulum"], fits["damped_spring"]
    if length_m:
        _derive(p, "g", "m/s^2", lambda q: length_m * _w0sq(q[2], q[1]))
    else:
        _derive(p, "L_if_g_9.81", "m", lambda q: G_STD / _w0sq(q[2], q[1]))
    if mass_kg:
        _derive(sp, "k", "N/m", lambda q: mass_kg * _w0sq(q[2], q[1]))

    out = [fits[m] for m in MODELS]
    best = min(f["aic"] for f in out)
    for f in out:
        f["delta_aic"] = f["aic"] - best
        f.pop("_popt")
        f.pop("_pcov")
    return out
