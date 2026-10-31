"""Card-anchored stabilisation: measure the target relative to the reference card in every frame.

position = (target centre - card centre) / card width * known card width. A head-worn camera that translates or
zooms moves the card and the target together, so both drop out of the ratio. NOT removed: roll (rotation about the
optical axis) rotates the target-card offset vector, so a big offset plus a time-varying roll leaks into x and y. Keep
the card close to the ball and the head level; the synthetic tests bound the error at about 2 degrees of roll."""
import numpy as np
from scipy.ndimage import median_filter

from bw.phys.calibrate import PRESETS_MM

MAX_DROPOUT = 3        # interpolate card gaps up to this many frames
MIN_FOUND_PCT = 70.0   # refuse a clip whose card is detected in fewer frames than this
JITTER_KERNEL = 5      # median filter on the card box so box jitter does not become ball motion


class CardLost(ValueError):
    pass


def _frames(t_s, fps):
    return np.rint(np.asarray(t_s, float) * fps).astype(int)


def card_stats(traj):
    """card_frames_found_pct (detections inside the target's frame span) and max_card_scale_change_pct
    ((max - min) / median of the card width); both None without a reference track."""
    ref = traj.get("reference")
    if not ref or "t_s" not in ref:
        return {"card_frames_found_pct": None, "max_card_scale_change_pct": None}
    f, cf = _frames(traj["t_s"], traj["fps"]), _frames(ref["t_s"], traj["fps"])
    span = f[-1] - f[0] + 1
    found = np.count_nonzero((cf >= f[0]) & (cf <= f[-1]))
    w = np.asarray(ref["width_px"], float)
    return {"card_frames_found_pct": 100.0 * found / span, "max_card_scale_change_pct": 100.0 * float(np.ptp(w) / np.median(w))}


def _card_per_frame(ref, frames, fps):
    """Card (cx, cy, w) on every target frame: interpolate gaps of at most MAX_DROPOUT frames, NaN elsewhere."""
    cf = _frames(ref["t_s"], fps)
    cols = np.array([ref["cx"], ref["cy"], ref["width_px"]], float)
    full = np.arange(frames[0], frames[-1] + 1)
    out = np.full((3, len(full)), np.nan)
    seen = np.isin(full, cf)
    for i in range(3):
        out[i, seen] = cols[i][np.searchsorted(cf, full[seen])]
    idx = np.flatnonzero(seen)
    for a, b in zip(idx[:-1], idx[1:]):
        if 1 < b - a <= MAX_DROPOUT + 1:
            out[:, a + 1:b] = [np.interp(full[a + 1:b], full[[a, b]], out[i, [a, b]]) for i in range(3)]
    return full, out


def _smooth(card):
    """Median filter each run of consecutive card frames separately, so a gap never leaks across."""
    ok = ~np.isnan(card[0])
    out = card.copy()
    edges = np.flatnonzero(np.diff(np.r_[0, ok, 0]))
    for a, b in zip(edges[::2], edges[1::2]):
        out[:, a:b] = median_filter(card[:, a:b], size=(1, JITTER_KERNEL), mode="nearest")
    return out


def stabilize_card(traj, width_mm=PRESETS_MM["credit card"]):
    """Stabilised trajectory from a track_object dict that carries the per-frame card box in traj['reference'].

    Returns t_s, x_m, y_m (metres relative to the card centre), the pixel-equivalent cx, cy and a scale dict so report.py
    and fit code can treat it like a tripod trajectory, plus card_frames_found_pct, max_card_scale_change_pct,
    n_interpolated, n_missing. Raises CardLost when there is no card track or it is found in fewer than 70% of frames."""
    ref = traj.get("reference")
    if not ref or "t_s" not in ref:
        raise CardLost("stabilisation needs a per-frame reference track; pass --reference 'credit card'")
    stats = card_stats(traj)
    if stats["card_frames_found_pct"] < MIN_FOUND_PCT:
        raise CardLost(f"card found in {stats['card_frames_found_pct']:.0f}% of frames; need at least {MIN_FOUND_PCT:.0f}% "
                       "(keep the card in view, or film it again)")
    fps = traj["fps"]
    bf = _frames(traj["t_s"], fps)
    full, card = _card_per_frame(ref, bf, fps)
    raw_seen = np.isin(full, _frames(ref["t_s"], fps))
    filled = ~np.isnan(card[0])
    card = _smooth(card)
    pos = np.clip(bf - full[0], 0, len(full) - 1)
    keep = filled[pos]
    ccx, ccy, cw = card[:, pos[keep]]
    rx = (np.asarray(traj["cx"], float)[keep] - ccx) / cw
    ry = (np.asarray(traj["cy"], float)[keep] - ccy) / cw
    w_med = float(np.median(cw))
    wide = median_filter(cw, size=15, mode="nearest")
    m = width_mm / 1000 / w_med
    scale = {"m_per_px": m, "rel_unc": float(np.std(cw / wide - 1)), "source": "reference-stabilized",
             "reference_width_mm": width_mm, "reference_width_px": w_med}
    return {**stats, "t_s": np.asarray(traj["t_s"], float)[keep].tolist(), "x_m": (rx * width_mm / 1000).tolist(), "y_m": (ry * width_mm / 1000).tolist(),
            "cx": (rx * w_med + np.median(ccx)).tolist(), "cy": (ry * w_med + np.median(ccy)).tolist(), "scale": scale,
            "n_interpolated": int(np.count_nonzero(filled & ~raw_seen & np.isin(full, bf))),
            "n_missing": int(np.count_nonzero(~keep))}
