"""Synthetic trajectories and SAM wire text for the phys tests (no video, no API)."""
import numpy as np

G = 9.80665
RNG_SEED = 7


def times(seconds=10.0, fps=30.0):
    return np.arange(0, seconds, 1 / fps)


def pendulum(L=0.5, g=G, A=0.08, tau=5.0, phi=0.4, seconds=12.0, fps=30.0, noise=0.0005, seed=RNG_SEED):
    """x(t) of a damped pendulum (metres), y constant. Returns t, x, y, T (damped period)."""
    rng = np.random.default_rng(seed)
    t = times(seconds, fps)
    w0 = np.sqrt(g / L)
    wd = np.sqrt(w0**2 - 1 / tau**2)
    x = A * np.exp(-t / tau) * np.cos(wd * t + phi) + 0.3 + rng.normal(0, noise, t.size)
    y = np.full_like(t, 0.2) + rng.normal(0, noise, t.size)
    return t, x, y, 2 * np.pi / wd


def spring(T=0.8, tau=3.0, A=0.06, phi=0.3, seconds=10.0, fps=30.0, noise=0.0005, seed=RNG_SEED):
    """y(t) of a damped spring-mass (vertical oscillation), x constant."""
    rng = np.random.default_rng(seed)
    t = times(seconds, fps)
    y = A * np.exp(-t / tau) * np.cos(2 * np.pi * t / T + phi) + 0.5 + rng.normal(0, noise, t.size)
    x = np.full_like(t, 0.1) + rng.normal(0, noise, t.size)
    return t, x, y


def free_fall(g=G, y0=0.1, v0=0.0, seconds=0.6, fps=60.0, noise=0.001, seed=RNG_SEED):
    rng = np.random.default_rng(seed)
    t = times(seconds, fps)
    y = y0 + v0 * t + g * t**2 / 2 + rng.normal(0, noise, t.size)
    x = np.full_like(t, 0.4) + rng.normal(0, noise, t.size)
    return t, x, y


def wire(boxes_by_frame, w=1280, h=720):
    """SAM wire text from {frame: [(id, cx, cy, bw, bh)]} (pixel centres, box sizes)."""
    out = []
    for f in sorted(boxes_by_frame):
        parts = []
        for oid, cx, cy, bw, bh in boxes_by_frame[f]:
            x1, y1 = cx - bw / 2, cy - bh / 2
            parts.append(f"{oid}<|box;x1={x1:.2f};y1={y1:.2f};x2={x1 + bw - 1:.2f};y2={y1 + bh - 1:.2f};w={w};h={h};c=0.9|>")
        out.append(f"<{f}f>" + ",".join(parts))
    return "\n".join(out) + "\n"
