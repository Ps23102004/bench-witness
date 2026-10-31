"""One-page HTML report (inline CSS, base64 PNG) and an overlay mp4 of the fitted curve over the video."""
import argparse
import base64
import html
import io
import json
import math
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from bw.cache import CACHE_DIR, file_sha256
from bw.config import PHYS_PROTOCOL_PATH, PHYS_SEAL_PATH, REPO
from bw.cost import car_summary, cost_line
from bw.phys.judge import build_prompt, judge_key
from bw.phys.scoreboard import git_state
from bw.render import probe
from bw.seal import SealError, check_seal
from bw.spend import SPEND_PATH

CSS = """body{font:15px/1.45 system-ui,sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#1b1b1b;background:#fff}
h1{font-size:22px;margin:0 0 4px}.head{font-size:28px;font-weight:600;margin:12px 0}.muted{color:#666}
table{border-collapse:collapse;width:100%;font-size:13px;margin:12px 0}td,th{border-bottom:1px solid #ddd;padding:4px 6px;text-align:left}
tr.chosen{background:#eef6ee;font-weight:600}img{max-width:100%}ul{margin:4px 0}
footer{margin-top:28px;border-top:2px solid #ddd;padding-top:8px;font-size:12px;color:#555}footer dl{display:grid;grid-template-columns:max-content 1fr;gap:2px 12px;margin:6px 0}
footer dt{font-weight:600}footer dd{margin:0;word-break:break-all}.badge{display:inline-block;border:1px solid #888;border-radius:10px;padding:1px 9px;font-weight:600}
.cached{background:#fff3cd;border:1px solid #d9b100;border-radius:3px;padding:0 6px;font-weight:700}"""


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


def report_html(traj, fits, choice, *, scale, title="run", footer=""):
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
{footer}
</body></html>"""


# ---- provenance footer ---------------------------------------------------------------------------------------------------

_TOL_LABEL = {"length_m": "1 mm", "ball_diameter_mm": "1 mm", "mass_kg": "1 g"}


def _seal_line(repo):
    seal = Path(repo) / "docs" / "phys-protocol.sha256"
    parts = seal.read_text().split() if seal.exists() else []
    if not parts:
        return "protocol not sealed"
    line = f"protocol sealed: sha256 {parts[0][:12]}… {parts[1] if len(parts) > 1 else ''} {parts[2] if len(parts) > 2 else ''}".rstrip()
    proto = Path(repo) / "docs" / PHYS_PROTOCOL_PATH.name
    if proto.exists():
        try:
            check_seal(proto, seal)
        except SealError:
            line += " (protocol edited since sealing: DEVIATION)"
    return line


def _capture_badge(context):
    cap = (context or {}).get("capture")
    cap = cap if isinstance(cap, dict) else {}
    mode = cap.get("mode")
    if mode == "glasses-stabilized":
        detail = "".join(f"; {label} {cap[k]:g}%" for k, label in (("card_frames_found_pct", "card found in"), ("max_card_scale_change_pct", "max card scale change"))
                         if isinstance(cap.get(k), (int, float)))
        return "Ray-Ban Meta, card-stabilised", detail.lstrip("; ")
    if mode in (None, "tripod"):  # a missing key means a tripod clip
        return "phone on tripod", ""
    return f"capture mode: {mode}", ""


def _prompt_hash(choice, fits, context, cache_dir):
    if choice.get("source") != "wonder":
        return "no model call (lowest AIC)"
    ctx = context or {}
    for c in (ctx, {k: v for k, v in ctx.items() if k != "capture"}):  # the capture key may have been added after the call
        key = judge_key(build_prompt(fits, c))
        if (Path(cache_dir) / f"{key}.txt").exists():
            return f"{key[:16]} (judge cache key)"
    return "not in cache"


def _spoken_block(clip_dir):
    path = Path(clip_dir) / "spoken.json"
    if not path.exists():
        return ""
    e = html.escape
    head = "<h3>Spoken notes <span class='muted'>(speech, not ground truth)</span></h3>"
    try:
        sp = json.loads(path.read_text())
        quotes = sp.get("source_quote_per_field") or {}
        agree = sp.get("agreement") or {}
        rows = ""
        for key, label in (("length_m", "string length (m)"), ("ball_diameter_mm", "ball diameter (mm)"), ("mass_kg", "mass (kg)")):
            a = agree.get(key) or {}
            if a.get("within_tol") is None:
                verdict = a.get("reason", "") if a else ""
            else:
                verdict = f"{'within' if a['within_tol'] else 'outside'} {_TOL_LABEL[key]} (diff {a['abs_diff']:g}, {a['pct_diff']:.2f}%)"
            rows += (f"<tr><td>{e(label)}</td><td>{e(str(sp.get(key)))}</td><td>{e(str(a['typed'])) if a.get('typed') is not None else ''}</td>"
                     f"<td>{e(str(quotes.get(key) or ''))}</td><td>{e(str(verdict))}</td></tr>")
        notes = "".join(f"<li>{e(str(n))}</li>" for n in sp.get("notes") or [])
        return (f"{head}<div class='muted'>{e(str(sp.get('source')))} extraction ({e(str(sp.get('model')))}), confidence {e(str(sp.get('confidence')))}"
                f"{', compared with typed row ' + e(str(sp.get('typed_row'))) if sp.get('typed_row') else ''}</div>"
                f"<table><tr><th>field</th><th>spoken</th><th>typed (tape)</th><th>words</th><th>agreement</th></tr>{rows}</table>"
                f"{f'<ul>{notes}</ul>' if notes else ''}<details><summary>transcript</summary>{e(str(sp.get('transcript', '')))}</details>")
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        return f"{head}<div class='muted'>spoken.json unreadable</div>"


def footer_html(clip_dir, fits, choice, context=None, *, cached=False, repo=REPO, spend_path=SPEND_PATH, cache_dir=CACHE_DIR, git=None):
    """Provenance footer plus the optional spoken-notes block. Every string goes through html.escape."""
    e = html.escape
    clip_dir = Path(clip_dir)
    git = git or git_state(repo)
    video = clip_dir / "video.mp4"
    summary = car_summary(clip_dir, spend_path)
    models = ", ".join(sorted(summary["by_model"])) or "none recorded"
    badge, detail = _capture_badge(context)
    commit = f"{git['commit'][:10]} ({'dirty' if git.get('dirty') else 'clean'})" if git.get("commit") else "commit unknown"
    rows = [("capture", f"<span class='badge'>{e(badge)}</span>{' ' + e(detail) if detail else ''}"),
            ("protocol", e(_seal_line(repo))),
            ("code", e(commit)),
            ("video.mp4 sha256", e(file_sha256(video)) if video.exists() else "video.mp4 not found"),
            ("models", e(models)),
            ("prompt hash", e(_prompt_hash(choice, fits, context, cache_dir))),
            ("cost", e(cost_line(summary) if summary["calls"] else "cost not recorded"))]
    flag = " <span class='cached'>CACHED</span>" if cached else ""
    body = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in rows)
    return f"<footer>{_spoken_block(clip_dir)}<div><strong>Provenance</strong>{flag}</div><dl>{body}</dl></footer>"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Rewrite <measure dir>/report.html from its saved trajectory.json and fits.json, with the provenance footer (no API calls).")
    ap.add_argument("measure_dir")
    ap.add_argument("--cached", action="store_true", help="label the run as served from cache")
    a = ap.parse_args(argv)
    out = Path(a.measure_dir)
    traj, saved = (json.loads((out / n).read_text()) for n in ("trajectory.json", "fits.json"))
    clip = out if (out / "video.mp4").exists() else out.parent
    foot = footer_html(clip, saved["fits"], saved["choice"], saved.get("context"), cached=a.cached, repo=REPO, spend_path=SPEND_PATH, git=git_state(REPO))
    (out / "report.html").write_text(report_html(traj, saved["fits"], saved["choice"], scale=saved["scale"], title=out.name, footer=foot))
    print(f"-> {out / 'report.html'}")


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


if __name__ == "__main__":
    main()
