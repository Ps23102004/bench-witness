"""Oct 29 gate scorer and Oct 30 kill-test matrix. Thresholds mirror docs/walkaround-witness-protocol-v1.md."""
import argparse
import json
from pathlib import Path

import yaml

from bw.ablation import wilson
from bw.car_panels import id_swaps
from bw.ledger import MIN_CONFIDENCE
from bw.packs import CAR, PackError, pack_for_run

THRESH = {"c1_frac": 0.80, "c1_panels": 4, "c1_swaps": 0,  # c1: >= 4 panels in >= 80% of frames, zero ID swaps
          "c2_min": 4, "c3_caught_min": 3, "c3_false_max": 1, "c3_glossy_max": 1,  # c2: 4 of 5; c3: 3 of 4 caught
          "c4_min": 8, "c4_window_s": 2.0,  # c4: 8 of 10 claims within +-2 s
          "conf_min": MIN_CONFIDENCE,  # same floor as the ledger: below it a finding is UNVERIFIABLE
          "defects": 5, "real_min": 2, "false_n": 4, "true_n": 6}  # pre-registered denominators of the gate set
NOT_DAMAGE = ("clean", "unverifiable")
CONDITIONS = tuple(c for c in CAR.conditions if c != "unverifiable")  # alias of the car pack


def gate_pack(run_dirs):
    """The one measured pack of these runs. The gate and kill test are pre-registered for the car scenario only, so a run
    of any unmeasured (demo) pack is refused, and so is a mix of packs."""
    found = {}
    for rd in run_dirs:
        p = pack_for_run(rd)
        if not p.measured:
            raise PackError(f"{rd}: pack {p.name!r} is not measured. It is an unmeasured demo and not part of the pre-registered "
                            f"test (docs/walkaround-witness-protocol-v1.md covers the car scenario only), so the gate will not score it.")
        found[p.name] = p
    if len(found) != 1:
        raise PackError(f"runs mix packs {sorted(found)}; score one measured pack at a time")
    return next(iter(found.values()))


def _load(path):
    return json.loads(Path(path).read_text())


def _truth(rd, pack=CAR):
    """truth.yaml, validated against the pack's area and condition vocabulary (a typo would silently shrink the false-flag rate)."""
    panels, conditions = pack.areas, tuple(c for c in pack.conditions if c != "unverifiable")
    path = Path(rd) / "truth.yaml"
    t = yaml.safe_load(path.read_text())

    def bad(msg):
        raise ValueError(f"{path}: {msg}")
    if set(t.get("panels") or {}) != set(panels):
        bad(f"panels must be exactly the vocabulary; off: {sorted(set(t.get('panels') or {}) ^ set(panels))}")
    for p, c in t["panels"].items():
        c in conditions or bad(f"unknown condition {c!r} for {p}")
    for d in (t.get("real_defects") or []) + (t.get("planted") or []):
        d.get("panel") in panels or bad(f"defect on unknown panel {d.get('panel')!r}")
        d.get("condition") in conditions or bad(f"unknown condition {d.get('condition')!r}")
    t.get("glossy_panel") is None or t["glossy_panel"] in panels or bad(f"unknown glossy_panel {t['glossy_panel']!r}")
    for i, tc in enumerate(t.get("claims") or []):
        tc.get("panel") in panels and tc.get("t_s") is not None and "truth" in tc or bad(f"claim {i} needs truth, a vocabulary panel and t_s")
    return t


def _findings(path):
    d = _load(path)
    return d["findings"] if isinstance(d, dict) else d


def _flagged(findings):
    """Panels with at least one damage finding at or above the confidence floor."""
    return {f["panel"] for f in findings if f.get("condition") not in NOT_DAMAGE and f.get("confidence", 0) >= THRESH["conf_min"]}


def _stability(rd):
    """(4th-best panel fraction of frames with a mask, id swaps). Needs panels.json n_frames and the SAM raw concept files."""
    pj = _load(Path(rd) / "panels.json")
    n = pj.get("n_frames")
    if not n:
        raise ValueError(f"{rd}/panels.json has no n_frames: c1 would not count unmasked tail frames")
    fr = sorted((len({r[0] for r in rows}) / n if n else 0.0 for rows in pj["panels"].values()), reverse=True)
    k = THRESH["c1_panels"]
    sam = Path(rd) / "sam"  # reinit-* files are box-prompt re-runs whose ids are unrelated to the concept runs
    raw = {p.stem: p.read_text() for p in sam.glob("*.txt") if not p.name.startswith("reinit-")}
    if not raw:
        raise ValueError(f"{sam} has no SAM concept .txt files: id swaps cannot be checked")
    return (fr[k - 1] if len(fr) >= k else 0.0), id_swaps(raw)


def _match(tc, claims):
    """Voice claim whose turn, padded by the c4 window, contains the truth t_s; same panel first, then nearest."""
    w = THRESH["c4_window_s"]
    near = [c for c in claims if c["t_start_s"] - w <= tc["t_s"] <= c["t_end_s"] + w]
    return min(near, key=lambda c: (c["panel"] != tc["panel"], abs((c["t_start_s"] + c["t_end_s"]) / 2 - tc["t_s"])), default=None)


def score_gate(run_dirs, arm="sam_crops") -> dict:
    pack = gate_pack(run_dirs)
    stab, swaps, hits, defects, real = [], 0, 0, 0, 0
    caught = false_n = flags = true_n = glossy = ok = total = 0
    for rd in [Path(r) for r in run_dirs]:
        t, claims = _truth(rd, pack), _load(rd / "claims.json")
        f, sw = _stability(rd)
        stab.append(f)
        swaps += sw
        found = _findings(rd / f"findings.{arm}.json")
        seen = _flagged(found)
        real += len(t.get("real_defects") or [])
        for d in (t.get("real_defects") or []) + (t.get("planted") or []):
            defects += 1
            hits += d["panel"] in seen
        status = {r["claim_idx"]: r["status"] for r in _load(rd / f"ledger.{arm}.json")}
        for tc in t.get("claims") or []:
            c = _match(tc, claims)  # joined by time and panel: Voice turn indexes are unknown before the run
            contradicted = bool(c) and status.get(c["idx"]) == "CONTRADICTED"
            if tc["truth"]:
                true_n += 1
                flags += contradicted
            else:
                false_n += 1
                caught += contradicted
            total += 1
            ok += bool(c and c["status"] == "mapped" and c["panel"] == tc["panel"])
        if t.get("glossy_panel"):  # the clean glossy panel in direct sun: damage findings on it are false flags
            glossy += sum(f["panel"] == t["glossy_panel"] and bool(_flagged([f])) for f in found)
    c1 = (min(stab, default=0.0), swaps)
    c3 = {"false_caught": caught, "false_n": false_n, "false_flags_on_true": flags, "true_n": true_n, "glossy_flags": glossy}
    ok_by = {"c1": c1[0] >= THRESH["c1_frac"] and swaps <= THRESH["c1_swaps"],
             "c2": hits >= THRESH["c2_min"],
             "c3": caught >= THRESH["c3_caught_min"] and flags <= THRESH["c3_false_max"] and glossy <= THRESH["c3_glossy_max"],
             "c4": ok >= THRESH["c4_min"]}
    fails = [k for k, v in ok_by.items() if not v]
    if (defects, false_n, true_n) != (THRESH["defects"], THRESH["false_n"], THRESH["true_n"]) or real < THRESH["real_min"]:
        fails.append("protocol")  # truth set does not match the pre-registered 5 defects (>= 2 real), 4 false and 6 true claims
    return {"c1_stability": c1, "c2_panel_hits": (hits, defects), "c3_claims": c3, "c4_voice": (ok, total),
            "pass": not fails, "fails": fails}


def _arm_runs(rd, arm):
    """Per-run flagged-panel sets: findings.<arm>.run<N>.json when present, else the single findings.<arm>.json."""
    files = sorted(Path(rd).glob(f"findings.{arm}.run*.json")) or [Path(rd) / f"findings.{arm}.json"]
    return [_flagged(_findings(f)) for f in files]


def _cell(k, n):
    return {"k": k, "n": n, "ci": wilson(k, n)}


def kill_matrix(run_dirs, arms, out_dir="results") -> dict:
    """Pooled over cars, no exclusions. Majority vote over the cached runs decides a flag; planted defects are a separate line.

    False flags use the clean panels of cars whose truth has a signed estimator checklist (protocol rule);
    a planted panel is clean on the checklist, so it is left out of the clean denominator.
    """
    out, run_dirs = {}, [Path(r) for r in run_dirs]
    pack = gate_pack(run_dirs)
    for arm in arms:
        rk = rn = pk = pn = ffk = clean = agree = cells = 0
        multi = False
        for rd in run_dirs:
            t = _truth(rd, pack)
            runs = _arm_runs(rd, arm)
            multi |= len(runs) > 1
            need = len(runs) // 2 + 1
            flagged = {p for p in pack.areas if sum(p in r for r in runs) >= need}
            if len(runs) > 1:
                agree += sum(len({p in r for r in runs}) == 1 for p in pack.areas)
                cells += len(pack.areas)
            real = {d["panel"] for d in t.get("real_defects") or []}
            planted = {d["panel"] for d in t.get("planted") or []}
            rn += len(real); rk += len(real & flagged)
            pn += len(planted); pk += len(planted & flagged)
            if (t.get("source") or {}).get("signed_checklist_path"):
                ok = {p for p, c in t["panels"].items() if c == "clean"} - real - planted
                clean += len(ok)
                ffk += len(ok & flagged)
        out[arm] = {"real": _cell(rk, rn), "planted": _cell(pk, pn), "false_flags": _cell(ffk, clean), "clean_panels": clean,
                    "run_agreement": agree / cells if multi and cells else None}
    o = Path(out_dir)
    o.mkdir(parents=True, exist_ok=True)
    (o / "kill-test.json").write_text(json.dumps(out, indent=2))
    (o / "kill-test.md").write_text(_markdown(out, len(run_dirs)))
    return out


def _ci(c):
    return f"{c['k']}/{c['n']} [{c['ci'][0]:.2f}, {c['ci'][1]:.2f}]"


def _markdown(m, cars):
    lines = [f"# Kill test ({cars} cars, pooled, no exclusions)", "",
             "| arm | real defects k/N [95% Wilson] | findings-based false flags / clean panels [95% Wilson] | run agreement |", "|---|---|---|---|"]
    for arm, a in m.items():
        ag = "-" if a["run_agreement"] is None else f"{a['run_agreement']:.2f}"
        lines.append(f"| {arm} | {_ci(a['real'])} | {_ci(a['false_flags'])} | {ag} |")
    lines += ["", "Planted defects (synthetic control, never counted in recall):", ""]
    lines += [f"- {arm}: {_ci(a['planted'])}" for arm, a in m.items()]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Score the Oct 29 gate; --kill also writes the Oct 30 matrix")
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--arm", default="sam_crops")
    ap.add_argument("--kill", nargs="*", metavar="ARM", help="also write results/kill-test.* for these arms")
    ap.add_argument("--out", default="results")
    a = ap.parse_args(argv)
    try:
        g = score_gate(a.runs, a.arm)
    except PackError as e:
        raise SystemExit(f"bw.gate: {e}")
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "gate.json").write_text(json.dumps(g, indent=2))
    if a.kill is not None:
        kill_matrix(a.runs, a.kill or [a.arm], out_dir=a.out)
    print("GATE: PASS" if g["pass"] else f"GATE: FAIL [{', '.join(g['fails'])}]")
    return g


if __name__ == "__main__":
    main()
