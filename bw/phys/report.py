"""One-page HTML report (inline CSS, base64 PNG) and an overlay mp4 of the fitted curve over the video."""
import base64
import html
import io
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from bw.render import probe

CSS = """body{font:15px/1.45 system-ui,sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#1b1b1b;background:#fff}
h1{font-size:22px;margin:0 0 4px}.head{font-size:28px;font-weight:600;margin:12px 0}.muted{color:#666}
table{border-collapse:collapse;width:100%;font-size:13px;margin:12px 0}td,th{border-bottom:1px solid #ddd;padding:4px 6px;text-align:left}
tr.chosen{background:#eef6ee;font-weight:600}img{max-width:100%}ul{margin:4px 0}"""


def fmt(v):
    """value ± se with the se to 2 significant figures and the value to the same decimal place."""
    val, se = v["value"], v["se"]
    if not (math.isfinite(se) and se > 0):
        return f"{val:.4g} {v['unit']}"
    d = max(0, 1 - int(math.floor(math.log10(se))))
    return f"{val:.{d}f} ± {se:.{d}f} {v['unit']}"


def _figure(traj, fit, m_per_px):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    t = np.asarray(traj["t_s"])
    x, y = np.asarray(traj["cx"]) * m_per_px, np.asarray(traj["cy"]) * m_per_px
    rx, ry = np.asarray(fit["residual_x"]), np.asarray(fit["residual_y"])
    fig, (a, b) = plt.subplots(2, 1, figsize=(9, 6), sharex=True, gridspec_kw={"height_ratios": [3, 1.3]})
    for obs, res, lab, c in ((x, rx, "x", "#1f6feb"), (y, ry, "y (down)", "#d1495b")):
        a.plot(t, obs, ".", ms=3, color=c, alpha=0.6, label=f"{lab} tracked")
        a.plot(t, obs - res, "-", lw=1.4, color=c, label=f"{lab} {fit['model']} fit")
        b.plot(t, res * 1000, ".", ms=2, color=c)
    a.set_ylabel("position (m)")
    a.legend(fontsize=8, ncol=2)
    b.axhline(0, color="#888", lw=0.8)
    b.set_ylabel("residual (mm)")
    b.set_xlabel("time (s)")
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode()


def report_html(traj, fits, choice, *, scale, title="run"):
    e = html.escape
    chosen = next(f for f in fits if f["model"] == choice["chosen_model"])
    head = " · ".join(f"{e(k)} = {e(fmt(v))}" for k, v in choice["physical_params"].items()) or "no headline parameter"
    rows = "".join(
        f"<tr class='{'chosen' if f is chosen else ''}'><td>{e(f['model'])}</td><td>{f['k']}</td><td>{f['rms'] * 1000:.2f}</td>"
        f"<td>{f['aic']:.1f}</td><td>{f['delta_aic']:.1f}</td>"
        f"<td>{'<br>'.join(f'{e(k)} = {e(fmt(v))}' for k, v in f['derived'].items())}</td></tr>" for f in fits)
    caveats = "".join(f"<li>{e(c)}</li>" for c in choice.get("caveats", []))
    conf = choice.get("confidence")
    src = "Muse Wonder" if choice.get("source") == "wonder" else "lowest AIC (no model call)"
    ref = traj.get("reference") or {}
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)} physics fit</title><style>{CSS}</style></head><body>
<h1>{e(title)}: {e(traj.get('target_phrase', 'object'))}</h1>
<div class="muted">{traj['n']} samples at {traj['fps']:g} fps · scale {scale['m_per_px'] * 1000:.4f} mm/px ± {scale['rel_unc'] * 100:.1f}% ({e(scale['source'])}{', ' + e(ref['phrase']) if ref.get('phrase') else ''})</div>
<div class="head">{e(choice['chosen_model'])}: {head}</div>
<p>Chosen by {src}{f', confidence {conf:.2f}' if isinstance(conf, (int, float)) else ''}. {e(choice.get('reason', ''))}</p>
{f'<ul>{caveats}</ul>' if caveats else ''}
<img alt="tracked positions, fitted curve and residuals" src="data:image/png;base64,{_figure(traj, chosen, scale['m_per_px'])}">
<table><tr><th>model</th><th>params</th><th>RMS (mm)</th><th>AIC</th><th>ΔAIC</th><th>derived (± 1 SE)</th></tr>{rows}</table>
<p class="muted">Uncertainties are 1 standard error from the fit covariance; length-dimension values include the calibration scale spread. The model choice never changes a number: every value above is computed by the fitting code.</p>
</body></html>"""


def render_overlay(video_path, traj, fit, m_per_px, out_path, *, scale=0.5, max_out_s=30.0):
    """Fitted curve (line) and tracked points so far (dots) over the video; long clips become a time-lapse
    (every k-th frame) so the output stays near max_out_s. Same ffmpeg frame-pipe pattern as bw.render."""
    w, h, fps, dur = probe(video_path)
    stride = max(1, math.ceil(dur / max_out_s))
    sw, sh = max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)
    fw, fh = traj["frame_size"]
    t = np.asarray(traj["t_s"])
    sx, sy = sw / fw, sh / fh
    px = (np.asarray(traj["cx"]) - np.asarray(fit["residual_x"]) / m_per_px) * sx
    py = (np.asarray(traj["cy"]) - np.asarray(fit["residual_y"]) / m_per_px) * sy
    ox, oy = np.asarray(traj["cx"]) * sx, np.asarray(traj["cy"]) * sy
    curve = list(zip(px.tolist(), py.tolist()))
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(video_path), "-vf", f"fps={fps},scale={sw}:{sh}",
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{sw}x{sh}",
                            "-r", str(fps), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                            str(out_path)], stdin=subprocess.PIPE)
    n, size = 0, sw * sh * 3
    try:
        while len(buf := dec.stdout.read(size)) == size:
            if n % stride == 0:
                now = n / fps
                img = Image.frombytes("RGB", (sw, sh), buf)
                d = ImageDraw.Draw(img)
                if len(curve) > 1:
                    d.line(curve, fill="#ffd400", width=2)
                for i in np.flatnonzero(t <= now)[-60:]:  # trail of the last 60 tracked samples
                    d.ellipse([ox[i] - 2, oy[i] - 2, ox[i] + 2, oy[i] + 2], fill="#00e0ff")
                if t[0] <= now <= t[-1]:
                    cx, cy = np.interp(now, t, px), np.interp(now, t, py)
                    d.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], outline="#ff3030", width=2)
                d.text((6, 4), f"{fit['model']}  t={now:5.2f}s" + (f"  x{stride} time-lapse" if stride > 1 else ""), fill="#ffffff")
                enc.stdin.write(img.tobytes())
            n += 1
        dec.stdout.close()
        dec.wait()
        enc.stdin.close()
        if enc.wait() or dec.returncode:
            raise RuntimeError("ffmpeg failed while rendering phys overlay (see stderr above)")
    except BaseException:
        dec.kill()
        enc.kill()
        Path(out_path).unlink(missing_ok=True)
        raise
    return Path(out_path)
