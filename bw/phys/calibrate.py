"""Metres per pixel from a reference object of known width (or a manual scale)."""
import numpy as np

# Width in mm of the box edge that faces the camera (long edge for sheets; hold them level).
PRESETS_MM = {"credit card": 85.6, "a4 paper": 297.0, "us letter": 279.4, "30 cm ruler": 300.0}
ALIASES = {"a4": "a4 paper", "letter": "us letter", "ruler": "30 cm ruler", "card": "credit card"}


def preset_for(phrase):
    """Width in mm for a reference phrase such as 'a credit card' or 'blue ruler'; None when no preset matches."""
    p = phrase.lower()
    for name in (*PRESETS_MM, *ALIASES):
        if name in p:
            return PRESETS_MM[ALIASES.get(name, name)]
    return None


def scale_from_reference(width_px, width_mm):
    """Median box width -> m/px. rel_unc = box-width spread (sd / median), a conservative stand-in for
    perspective, motion blur and mask-edge error; it does not shrink with more frames."""
    w = np.asarray(width_px, float)
    if w.size == 0 or np.median(w) <= 0:
        raise ValueError("no reference box widths to calibrate from")
    med = float(np.median(w))
    return {"m_per_px": width_mm / 1000 / med, "rel_unc": float(np.std(w) / med), "source": "reference",
            "reference_width_mm": width_mm, "reference_width_px": med}


def scale_from_manual(mm_per_px, rel_unc=0.0):
    if mm_per_px <= 0:
        raise ValueError("scale must be positive mm per pixel")
    return {"m_per_px": mm_per_px / 1000, "rel_unc": float(rel_unc), "source": "manual"}
