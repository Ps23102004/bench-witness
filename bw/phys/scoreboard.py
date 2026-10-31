"""g From a Phone scoreboard: grades claims A and D of docs/phys-protocol-v1.md from docs/phys-data.md and the fits.json files.

uv run python -m bw.phys.scoreboard [--data docs/phys-data.md] [--runs runs]  -> runs/phys-scoreboard.{json,md}

Code grades; nothing here calls the API. Thresholds are the protocol's, section 2."""
import argparse
import json
import math
import re
import statistics
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from scipy import stats

from bw.config import REPO, active_protocol
from bw.phys.fit import predict_pendulum_period
from bw.phys.judge import lowest_aic
from bw.seal import SealError, check_seal
from bw.spend import SPEND_PATH

A_IDS = ("P1", "P2", "P3", "P4")
D_ID = "P5"
EXPLORATORY_MODEL_IDS = ("P2", "P3")  # protocol section 3: drops are not part of the test
E_LIMIT = 0.03            # |e_i| <= 3%
T_LIMIT = 0.02            # |T_meas - T_pred| / T_pred <= 2%
SIGMA_L_M = 0.003         # tape length uncertainty, 3 mm
LENGTH_TOL_M = 0.001      # context.length_m vs data-file L
MAX_A_OVER_L = 0.17       # 10 degrees; the lite protocol (the archived draft's 0.26 is not used)
MIN_SWINGS = 5
T_PRED_TOL = 0.001        # committed T_pred vs recomputed
NOCARD_BUG_TOL = 1e-3     # a tape-length pendulum's g must not move with the scale
OUT_NAMES = ("phys-scoreboard.json", "phys-scoreboard.md")


# ---- data file -------------------------------------------------------------------------------------------------------

def g_ref(lat_deg, elevation_m):
    """Somigliana normal gravity at latitude, less the free-air correction 3.086e-6 per metre."""
    s2 = math.sin(math.radians(lat_deg)) ** 2
    return 9.7803253359 * (1 + 0.00193185265241 * s2) / math.sqrt(1 - 0.00669437999013 * s2) - 3.086e-6 * elevation_m


def _num(text, key):
    flat = re.sub(r"\([^)]*\)", " ", text)  # drop "(0.1 deg)", "(m)" so their digits are not read as values
    m = re.search(key + r"\s*:?\s*(-?\d+(?:\.\d+)?)", flat, re.I)
    return float(m[1]) if m else None


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_data(text):
    """{latitude, elevation, diameter_mm, clips: [{id, system, length_m (tape; None when unfilled), note}]} from the data file."""
    head = text.split("| id", 1)[0]
    site = {"latitude": _num(head, "latitude"), "elevation": _num(head, "elevation"), "diameter_mm": _num(head, "diameter")}
    clips, cols = [], None
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = _cells(line)
        if cols is None:
            if cells[0].lower() == "id":
                cols = {"id": 0, "system": next(i for i, c in enumerate(cells) if "system" in c.lower()),
                        "length": next(i for i, c in enumerate(cells) if "length" in c.lower()),
                        "note": next(i for i, c in enumerate(cells) if c.lower() == "note")}
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        cell = lambda k: cells[cols[k]] if cols[k] < len(cells) else ""
        raw = cell("length")
        clips.append({"id": cell("id"), "system": cell("system"), "note": cell("note"),
                      "length_m": float(raw) if re.fullmatch(r"\d+(?:\.\d+)?", raw) else None})
    return {**site, "clips": clips}


def _committed_t_pred(note):
    m = re.search(r"T_pred[^0-9<]*?(\d+(?:\.\d+)?)", re.sub(r"\([^)]*\)", " ", note))
    return float(m[1]) if m else None


# ---- per-clip grading ------------------------------------------------------------------------------------------------

def _load(runs, cid, sub="measure"):
    p = Path(runs) / cid / sub / "fits.json"
    return json.loads(p.read_text()) if p.exists() else None


def _row(doc, model):
    return next((f for f in (doc or {}).get("fits", []) if f["model"] == model), None)


def _val(row, key):
    d = ((row or {}).get("derived") or {}).get(key)
    return None if d is None else d["value"]


def _pendulum(clip, site, runs, g0):
    """Everything the protocol asks of one pendulum clip. status is pass, fail, UNVERIFIABLE or no data."""
    out = {"id": clip["id"], "system": clip["system"], "length_tape_m": clip["length_m"], "reasons": []}
    if clip["length_m"] is None:
        return {**out, "status": "no data"}
    r = site["diameter_mm"] / 2000
    L = out["L_m"] = clip["length_m"] + r
    doc = _load(runs, clip["id"])
    row = _row(doc, "damped_pendulum")
    if row is None:
        return {**out, "status": "UNVERIFIABLE", "reasons": ["fits.json missing"]}
    g, T, A = _val(row, "g"), _val(row, "T"), _val(row, "A")
    ctx = doc.get("context") or {}
    why = out["reasons"]
    if ctx.get("length_m") is None or abs(ctx["length_m"] - L) > LENGTH_TOL_M + 1e-9:
        why.append(f"length: run used {ctx.get('length_m')} m, data-file L is {L:.4f} m (differs by more than 1 mm)")
    if A is None or A / L > MAX_A_OVER_L + 1e-9:
        why.append(f"amplitude: A/L = {'n/a' if A is None else f'{A / L:.3f}'} > {MAX_A_OVER_L}")
    swings = None if not T or ctx.get("duration_s") is None else ctx["duration_s"] / T
    if swings is None or swings < MIN_SWINGS:
        why.append(f"swings: {'n/a' if swings is None else f'{swings:.1f}'} full swings < {MIN_SWINGS}")
    out.update(T=T, A=A, A_over_L=None if A is None else A / L, swings=swings)
    if g is None:
        return {**out, "status": "UNVERIFIABLE", "reasons": why + ["no g in the damped_pendulum row"]}
    se = row["derived"]["g"]["se"]
    out.update(g=g, g_se=se, g_se_comb=math.hypot(se, g * SIGMA_L_M / L), e=(g - g0) / g0)
    out["e_se"] = out["g_se_comb"] / g0
    if A is not None:
        theta = math.asin(min(A / L, 1.0))
        out["bias"] = -(theta**2 / 8 + 2 * r**2 / (5 * L**2))
    out["status"] = "UNVERIFIABLE" if why else ("pass" if abs(out["e"]) <= E_LIMIT else "fail")
    return out


def _drop(clip, runs):
    row = _row(_load(runs, clip["id"]), "free_fall")
    out = {"id": clip["id"], "system": clip["system"], "reasons": [], "status": "exploratory (no claim)"}
    if row is not None:
        out["g"] = _val(row, "g")
    return out


def claim_a(by_id, g0):
    clips = [by_id.get(i) or {"id": i, "status": "no data", "reasons": []} for i in A_IDS]
    k = sum(c["status"] != "no data" for c in clips)
    passes = sum(c["status"] == "pass" for c in clips)
    es = [c["e"] for c in clips if c.get("e") is not None]
    out = {"n": len(A_IDS), "k": k, "passes": passes, "clips": clips, "verdict": "not tested" if k < len(A_IDS) else "PASS" if passes == len(A_IDS) else "FAIL",
           "mean_e": None, "ci_half": None, "t_crit": None, "n_g": len(es)}
    if es:
        out["mean_e"] = statistics.fmean(es)
    if len(es) >= 2:
        out["t_crit"] = float(stats.t.ppf(0.975, len(es) - 1))
        out["ci_half"] = out["t_crit"] * statistics.stdev(es) / math.sqrt(len(es))
    return out


def claim_d(by_id, runs):
    p1, p4, p5 = (by_id.get(i, {}) for i in ("P1", "P4", D_ID))
    out = {"n": 1, "k": 0, "reasons": [], "verdict": "not tested"}
    if p1.get("g") is None or p4.get("g") is None or p5.get("L_m") is None:
        return out
    g_hat = statistics.fmean([p1["g"], p4["g"]])
    T_pred = predict_pendulum_period(p5["L_m"], g_hat)
    out.update(k=1, g_hat=g_hat, T_pred=T_pred, T_pred_committed=p5.get("T_pred_committed"), T_meas=p5.get("T"))
    why = out["reasons"]
    if p5.get("T") is None:
        why.append("fits.json missing")
    c = out["T_pred_committed"]
    if c is None:
        why.append("T_pred not committed in the data file")
    elif abs(c - T_pred) / T_pred > T_PRED_TOL:
        why.append(f"T_pred committed {c:.5f} s differs from recomputed {T_pred:.5f} s by more than 0.1%")
    for p, nm in ((p1, "P1"), (p4, "P4")):
        if p["status"] == "UNVERIFIABLE":
            out.setdefault("notes", []).append(f"{nm} is UNVERIFIABLE ({'; '.join(p['reasons'])}); its g is still used, as the protocol defines g_hat")
    if p5.get("T") is not None:
        out["error"] = abs(p5["T"] - T_pred) / T_pred
    out["verdict"] = "UNVERIFIABLE" if why else "PASS" if out["error"] <= T_LIMIT else "FAIL"
    return out


def _pct(x, signed=True):
    return f"{x * 100:+.2f}%" if signed else f"{x * 100:.2f}%"


def headline(A, D):
    if A["verdict"] == "PASS" and D["verdict"] == "PASS":
        return "g recovered within 3% on 4 clips; held-out period predicted within 2% (n = 4 and 1)"
    if A["verdict"] == "not tested":
        a = f"Claim A not tested (n = {A['k']}, needed {A['n']})"
    else:
        off = [f"{c['id']} {_pct(c['e'])}" if c["status"] == "fail" else f"{c['id']} UNVERIFIABLE ({c['reasons'][0].split(':')[0]})"
               for c in A["clips"] if c["status"] != "pass"]
        a = (f"Claim A: g within 3% of local g on all {A['n']} clips (n = {A['n']})" if not off else
             f"Claim A: g within 3% of local g on {A['passes']} of {A['n']} clips, not on {', '.join(off)} (n = {A['n']})")
    if D["verdict"] == "not tested":
        d = f"Claim D not tested (n = {D['k']}, needed {D['n']})"
    elif D["verdict"] == "UNVERIFIABLE":
        d = f"Claim D: UNVERIFIABLE ({D['reasons'][0]}) (n = 1)"
    elif D["verdict"] == "PASS":
        d = f"Claim D: held-out period predicted within 2% (error {_pct(D['error'], False)}) (n = 1)"
    else:
        d = f"Claim D: held-out period off by {_pct(D['error'], False)}, limit 2% (n = 1)"
    return f"{a}; {d}"


# ---- exploratory -----------------------------------------------------------------------------------------------------

def _model_choice(runs):
    out = []
    for cid in EXPLORATORY_MODEL_IDS:
        doc = _load(runs, cid, "blind")
        r = {"id": cid, "wonder": None, "source": None, "lowest_aic": None, "agree": None}
        if doc:
            r.update(wonder=doc["choice"]["chosen_model"], source=doc["choice"].get("source"), lowest_aic=lowest_aic(doc["fits"])["model"])
            r["agree"] = r["wonder"] == r["lowest_aic"]
        out.append(r)
    return out


def _glasses(clips, site, runs, g0, by_id):
    """G clips (head-worn camera, run with --stabilize-card): g and error against g_ref, with the capture block. No verdict;
    a missing fits.json or a failed run check is listed as a reason, not dropped."""
    out = []
    for c in clips:
        r = _pendulum(c, site, runs, g0)
        reasons = ["fits.json missing (the run failed or was not made)" if x == "fits.json missing" else x for x in r["reasons"]]
        if r["status"] == "no data":
            reasons = ["no length in the data row"]
        cap = ((_load(runs, c["id"]) or {}).get("context") or {}).get("capture")
        out.append({"id": c["id"], "system": c["system"], **{k: r.get(k) for k in ("L_m", "g", "g_se_comb", "e", "e_se", "A_over_L", "swings")},
                    "capture": cap, "reasons": reasons})
    return {"clips": out, "tripod": [{"id": i, "e": by_id[i].get("e"), "e_se": by_id[i].get("e_se")} for i in A_IDS if i in by_id and by_id[i].get("e") is not None]}


def _scale(runs, ids):
    out = []
    for cid in ids:
        model = "free_fall" if cid.startswith("F") else "damped_pendulum"
        a, b = (_val(_row(_load(runs, cid, sub), model), "g") for sub in ("measure", "nocard"))
        if a is None or b is None:
            continue
        diff = (b - a) / a
        out.append({"id": cid, "model": model, "g_card": a, "g_nocard": b, "diff": diff,
                    "bug": model == "damped_pendulum" and abs(diff) > NOCARD_BUG_TOL})
    return out


def _cost(spend_path, ids):
    clips, unattributed, total = {}, 0.0, 0.0
    pat = re.compile(r"(?:^|/)(" + "|".join(map(re.escape, ids)) + r")/") if ids else None
    p = Path(spend_path)
    for line in (p.read_text().splitlines() if p.exists() else []):
        if not line.strip():
            continue
        e = json.loads(line)
        usd, u = e["cost_usd"], e.get("usage") or {}
        total += usd
        m = pat.search(e.get("note", "")) if pat else None
        if not m:
            unattributed += usd
            continue
        c = clips.setdefault(m[1], {"usd": 0.0, "calls": 0, "frames": 0, "input_tokens": 0, "cached_tokens": 0})
        c["usd"] += usd
        c["calls"] += 1
        c["frames"] += u.get("video_frames_processed") or 0
        c["input_tokens"] += u.get("input_tokens") or 0
        c["cached_tokens"] += (u.get("input_tokens_details") or {}).get("cached_tokens") or 0
    return {"clips": clips, "unattributed_usd": unattributed, "total_usd": total}


# ---- assemble --------------------------------------------------------------------------------------------------------

def git_state(cwd=REPO):
    def git(*a):
        return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True)
    head = git("rev-parse", "HEAD")
    if head.returncode:
        return {"commit": None, "dirty": None, "dirty_paths": []}
    paths = [line[3:] for line in git("status", "--porcelain", "--untracked-files=all").stdout.splitlines()]
    paths = [p for p in paths if Path(p).name not in OUT_NAMES]  # the scoreboard's own output is not a code change
    return {"commit": head.stdout.strip(), "dirty": bool(paths), "dirty_paths": paths}


def build(data_path, runs, spend_path=SPEND_PATH, *, git=None, protocol=None):
    data = parse_data(Path(data_path).read_text())
    missing = [k for k in ("latitude", "elevation", "diameter_mm") if data[k] is None]
    if missing:
        raise SystemExit(f"{data_path}: fill in {', '.join(missing)} in the site header first (needed for g_ref and L)")
    g0 = g_ref(data["latitude"], data["elevation"])
    clips, by_id = [], {}
    for c in data["clips"]:
        if "PILOT" in c["note"].upper():
            r = {"id": c["id"], "system": c["system"], "status": "PILOT", "reasons": []}
        elif c["id"].startswith("P"):
            r = _pendulum(c, data, runs, g0)
            if c["id"] == D_ID:
                r["T_pred_committed"] = _committed_t_pred(c["note"])
        elif c["id"].startswith("F"):
            r = _drop(c, runs)
        else:
            r = {"id": c["id"], "system": c["system"], "status": "listed (no claim)", "reasons": []}
        clips.append(r)
        by_id[c["id"]] = r
    A, D = claim_a(by_id, g0), claim_d(by_id, runs)
    try:
        check_seal(*(protocol or active_protocol("phys")))
        deviation = None
    except (SealError, OSError) as e:
        deviation = str(e)
    ids = [c["id"] for c in data["clips"]]
    return {"generated": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git": git or git_state(),
            "deviation": deviation, "site": {**{k: data[k] for k in ("latitude", "elevation", "diameter_mm")}, "g_ref": g0},
            "clips": clips, "claims": {"A": A, "D": D}, "headline": headline(A, D),
            "exploratory": {"model_choice": _model_choice(runs), "scale": _scale(runs, [i for i in ids if i[0] in "PF" and not by_id[i]["status"] == "PILOT"]),
                            "glasses": _glasses([c for c in data["clips"] if c["id"].startswith("G")], data, runs, g0, by_id),
                            "cost": _cost(spend_path, ids)}}


# ---- markdown --------------------------------------------------------------------------------------------------------

def _f(x, spec=".4f"):
    return "-" if x is None else format(x, spec)


def render_md(b):
    s, A, D, g0 = b["site"], b["claims"]["A"], b["claims"]["D"], b["site"]["g_ref"]
    L = []
    if b["deviation"]:
        L += [f"**DEVIATION: {b['deviation']}**", ""]
    g = b["git"]
    L += ["# g From a Phone: scoreboard", "", f"**{b['headline']}**", "",
          f"Code commit {g['commit']}, working tree {'DIRTY (' + ', '.join(g['dirty_paths']) + ')' if g['dirty'] else 'clean' if g['dirty'] is False else 'unknown'}, scoreboard written {b['generated']}.",
          f"g_ref = {g0:.5f} m/s^2 (Somigliana, latitude {s['latitude']} deg, elevation {s['elevation']:g} m); ball diameter {s['diameter_mm']:g} mm.", "",
          "## Clips", "", "| id | system | status | L = tape + r (m) | g (m/s^2) | e | reasons |", "|---|---|---|---|---|---|---|"]
    for c in b["clips"]:
        L.append(f"| {c['id']} | {c['system']} | {c['status']} | {_f(c.get('L_m'))} | {_f(c.get('g'), '.4f')} | "
                 f"{'-' if c.get('e') is None else _pct(c['e'])} | {'; '.join(c['reasons'])} |")
    L += ["", f"## Claim A: pendulum g, {A['passes']}/{A['n']} ({A['verdict']})", "",
          "| clip | status | g_i | e_i | SE(g) fit | SE(g) with 3 mm L | SE(e) | A/L | swings | expected bias |", "|---|---|---|---|---|---|---|---|---|---|"]
    for c in A["clips"]:
        L.append(f"| {c['id']} | {c['status']} | {_f(c.get('g'))} | {'-' if c.get('e') is None else _pct(c['e'])} | {_f(c.get('g_se'))} | {_f(c.get('g_se_comb'))} | "
                 f"{'-' if c.get('e_se') is None else _pct(c['e_se'], False)} | {_f(c.get('A_over_L'), '.3f')} | {_f(c.get('swings'), '.1f')} | "
                 f"{'-' if c.get('bias') is None else _pct(c['bias'])} |")
    if A["mean_e"] is not None:
        ci = "" if A["ci_half"] is None else f" +/- {_pct(A['ci_half'], False)} (t = {A['t_crit']:.3f}, n = {A['n_g']}; interval {_pct(A['mean_e'] - A['ci_half'])} to {_pct(A['mean_e'] + A['ci_half'])})"
        L += ["", f"Mean signed error {_pct(A['mean_e'])}{ci}. The expected bias, -(theta^2/8 + 2 r^2/(5 L^2)), is information, not a correction."]
    L += ["", f"## Claim D: held-out period, n = 1 ({D['verdict']})", ""]
    if D["verdict"] == "not tested":
        L.append(f"Not tested (n = {D['k']}, needed {D['n']}): needs g from P1 and P4 and a P5 data row.")
    else:
        L.append(f"g_hat = {D['g_hat']:.4f} m/s^2 (mean of P1 and P4); T_pred = {D['T_pred']:.5f} s (committed: {_f(D['T_pred_committed'], '.5f')}); "
                 f"T_meas = {_f(D['T_meas'], '.5f')} s; error {'-' if 'error' not in D else _pct(D['error'], False)} (limit 2%).")
        L += [f"- {r}" for r in D["reasons"] + D.get("notes", [])]
    ex = b["exploratory"]
    L += ["", "## EXPLORATORY (no pass or fail, not pre-registered claims)", "", "### Model choice: Wonder blind vs lowest AIC", "",
          "| clip | Wonder | source | lowest AIC | agree |", "|---|---|---|---|---|"]
    for r in ex["model_choice"]:
        L.append(f"| {r['id']} | {r['wonder'] or 'no blind run'} | {r['source'] or '-'} | {r['lowest_aic'] or '-'} | {'-' if r['agree'] is None else 'yes' if r['agree'] else 'NO'} |")
    L += ["", "Agreement on easy cases cannot show that Wonder adds a capability.", "", "### Does the scale card matter", ""]
    if ex["scale"]:
        L += ["| clip | model | g with card | g no-card | difference |", "|---|---|---|---|---|"]
        L += [f"| {r['id']} | {r['model']} | {r['g_card']:.4f} | {r['g_nocard']:.4f} | {_pct(r['diff'])}{' BUG: a tape-length pendulum g must not depend on scale' if r['bug'] else ''} |" for r in ex["scale"]]
    else:
        L.append("No `runs/<id>/nocard/fits.json` yet.")
    gl = ex["glasses"]
    L += ["", "### Glasses clips G1, G2 (head-worn camera, card-anchored stabilisation)", "",
          "Larger error is expected; a failure is reported. No pass or fail. Roll and rolling shutter are not removed.", ""]
    if gl["clips"]:
        L += ["| clip | mode | g (m/s^2) | e vs g_ref | SE(e) | card found % | max card scale change % | reasons |", "|---|---|---|---|---|---|---|---|"]
        for r in gl["clips"]:
            cap = r["capture"] or {}
            L.append(f"| {r['id']} | {cap.get('mode', '-')} | {_f(r['g'])} | {'-' if r['e'] is None else _pct(r['e'])} | "
                     f"{'-' if r['e_se'] is None else _pct(r['e_se'], False)} | {_f(cap.get('card_frames_found_pct'), '.1f')} | "
                     f"{_f(cap.get('max_card_scale_change_pct'), '.1f')} | {'; '.join(r['reasons'])} |")
        L += ["", "Tripod P clips for comparison: " + (", ".join(f"{r['id']} {_pct(r['e'])}" for r in gl["tripod"]) or "none yet") + "."]
    else:
        L.append("No glasses clips (G1, G2) in the data file.")
    c = ex["cost"]
    L += ["", "### Cost", "", "| clip | USD | calls | SAM frames | input tokens | cached tokens |", "|---|---|---|---|---|---|"]
    L += [f"| {k} | {v['usd']:.4f} | {v['calls']} | {v['frames']} | {v['input_tokens']} | {v['cached_tokens']} |" for k, v in sorted(c["clips"].items())]
    L += ["", f"Not attributable to a clip: ${c['unattributed_usd']:.4f}. Total in the spend log: ${c['total_usd']:.4f}.", ""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Grade claims A and D of the phys protocol from the data file and fits.json files.")
    ap.add_argument("--data", default="docs/phys-data.md")
    ap.add_argument("--runs", default="runs")
    ap.add_argument("--spend", default=SPEND_PATH)
    a = ap.parse_args(argv)
    board = build(a.data, a.runs, a.spend)
    out = Path(a.runs)
    out.mkdir(parents=True, exist_ok=True)
    (out / OUT_NAMES[0]).write_text(json.dumps(board, indent=1))
    (out / OUT_NAMES[1]).write_text(render_md(board))
    print(board["headline"])
    print(f"-> {out / OUT_NAMES[0]}, {out / OUT_NAMES[1]}")


if __name__ == "__main__":
    main()
