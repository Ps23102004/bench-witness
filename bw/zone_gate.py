"""Glow Check scoreboard (docs/glow-protocol-v1.md section 4): per arm and the always_wrists prior, zone accuracy with a
Wilson CI, zone F1, false-CLEAN count, run-level bootstrap CI of F1, and claims A/B/C.

uv run python -m bw.zone_gate runs/D*
"""
import argparse
import hashlib
import json
import random
import subprocess
from pathlib import Path

from bw.ablation import wilson
from bw.cache import file_sha256
from bw.ledger import MIN_CONFIDENCE
from bw.packs import load_pack
from bw.uv_truth import exif_time, ordering_ok as uv_ordering_ok

ZONES = load_pack("doffing").areas
PRIMARY = "contact_crops"
PRIOR = "always_wrists"
BOOT_N, BOOT_SEED = 10_000, 20261101
EXPECTED = tuple(f"D{i:02d}" for i in range(1, 15))  # protocol section 2: n = 14, every filmed run stays in n
CONTROL_AFTER = (4, 8, 12)  # clean-control pairs, runs/controls/after_D04.json ... (protocol section 3)


def predicted(findings) -> dict[str, str]:
    """zone -> contaminated | clean | unverifiable. Missing, low-confidence or contradictory zones are unverifiable."""
    by = {}
    for f in findings:
        c = f["condition"] if f.get("confidence", 0) >= MIN_CONFIDENCE else "unverifiable"
        by.setdefault(f["panel"], set()).add(c)
    return {z: next(iter(by[z])) if len(by.get(z, ())) == 1 else "unverifiable" for z in ZONES}


def prior() -> dict[str, str]:
    return {z: "contaminated" if z.endswith("wrist") else "clean" for z in ZONES}


def _counts(pairs):
    """pairs of (pred, truth_bool) -> tp, fp, fn, correct, false_clean."""
    tp = sum(p == "contaminated" and t for p, t in pairs)
    fp = sum(p == "contaminated" and not t for p, t in pairs)
    fn = sum(p != "contaminated" and t for p, t in pairs)
    ok = sum((p == "contaminated") == t and p != "unverifiable" for p, t in pairs)
    return tp, fp, fn, ok, sum(p == "clean" and t for p, t in pairs)


def f1(tp, fp, fn):
    return 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 1.0


def _unv():
    return dict.fromkeys(ZONES, "unverifiable")


def _sealed(rd, name):
    """Bytes of <rd>/<name> in the latest `predict: <run> ...` commit that touched it, or None if never sealed. git runs in rd, so
    any cwd works (repo root with runs/Dnn, or elsewhere)."""
    try:
        g = lambda *a: subprocess.run(["git", *a], cwd=rd, capture_output=True, check=True).stdout
        c = g("log", "-1", "--format=%H", "-E", f"--grep=^predict: {rd.name}( |$)", "--", name).decode().strip()
        return g("show", f"{c}:./{name}") if c else None
    except (subprocess.CalledProcessError, OSError):
        return None


def _sealed_at(rd, name):
    """Committer time of the latest `predict: <run> ...` commit touching name, or None."""
    from datetime import datetime
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cI", "-E", f"--grep=^predict: {rd.name}( |$)", "--", name], cwd=rd,
                             capture_output=True, text=True, check=True).stdout.strip()
        return datetime.fromisoformat(out) if out else None
    except (subprocess.CalledProcessError, OSError, ValueError):
        return None


def _arm(rd, arm):
    """(zone predictions, tampered). Scored from the sealed git blob; a working copy that is unsealed or differs from it is tamper."""
    p, blob = rd / f"findings.{arm}.json", _sealed(rd, f"findings.{arm}.json")
    if blob is None:
        return _unv(), p.exists()  # no file at all is just a failed arm
    if not p.exists() or file_sha256(p) != hashlib.sha256(blob).hexdigest():
        return _unv(), True
    return predicted(json.loads(blob)["findings"]), False


def _control_ok(path, thr):
    """`uv_truth control` output {zones: {zone: glow_mm2}, pass}: passes when pass is true and every zone glows under the
    shared truth threshold. Missing or unreadable fails."""
    try:
        c = json.loads(Path(path).read_text())
        return c["pass"] is True and all(v < thr for v in c["zones"].values())
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def load_runs(run_dirs, arms, expected=EXPECTED):
    """([(run, reason, truth{zone: bool}, {arm: pred}, tampered_arms)], truth threshold). reason None = verifiable. Every expected
    run is read from <root>/<run> (root = the run dirs' one parent). Missing dir, no truth, ordering_ok not True, exposure_ok
    false, tampered seal (prediction.json or the primary arm) or a failed drift control -> UNVERIFIABLE: it stays in n and every
    zone counts as wrong for every arm (protocol sections 2-3). All verifiable runs must share one truth threshold."""
    dirs = [Path(d) for d in run_dirs]
    roots = {d.parent for d in dirs}
    if len(roots) != 1:
        raise SystemExit(f"run dirs must share one parent, got {sorted(map(str, roots))}")
    root = roots.pop()
    rt = root / "retakes.txt"
    extra = sorted({d.name for d in dirs} - set(expected) - set(rt.read_text().split() if rt.exists() else ()))
    if extra:
        raise SystemExit(f"unexpected run dirs {extra}: only {expected[0]}..{expected[-1]} are scored; list retakes in {rt}")
    rows, thresholds = [], {}
    for name in expected:
        rd = root / name
        t = json.loads((rd / "truth.json").read_text()) if (rd / "truth.json").exists() else None
        preds, tampered = {PRIOR: prior()}, []
        for a in arms:
            preds[a], bad = _arm(rd, a) if rd.is_dir() else (_unv(), False)
            tampered += [a] * bad
        pj = rd / "prediction.json"
        sealed_pj = _sealed(rd, pj.name) if rd.is_dir() else None
        if rd.is_dir() and (not pj.exists() or sealed_pj != pj.read_bytes()):
            tampered.append("prediction")
        elif sealed_pj is not None:  # the primary findings scored must be the bytes the sealed prediction was made from
            blob = _sealed(rd, f"findings.{PRIMARY}.json")
            if blob is None or hashlib.sha256(blob).hexdigest() != json.loads(sealed_pj)["findings_sha256"]:
                tampered.append(PRIMARY)
        photos = [rd / "uv_back.jpg", rd / "uv_palm.jpg"]
        order = uv_ordering_ok(rd, photos) if t is not None and all(p.exists() for p in photos) else None  # recomputed, never trusted
        reason = ("missing" if not rd.is_dir() else "no truth" if t is None else "tamper" if {PRIMARY, "prediction"} & set(tampered)
                  else "ordering" if order is not True else "exposure" if t.get("exposure_ok") is not True else None)
        if reason is None:  # a secondary arm sealed after the truth photos is not scored
            shot = min(exif_time(p) for p in photos)
            for a in arms:
                at = _sealed_at(rd, f"findings.{a}.json")
                if a != PRIMARY and at is not None and at >= shot:
                    preds[a] = _unv()
                    tampered.append(a)
        if reason is None:
            thresholds.setdefault(t["threshold"]["glow_mm2"], []).append(name)
        rows.append([name, reason, t, preds, tampered])
    if len(thresholds) > 1:
        raise SystemExit(f"verifiable runs were graded with different truth thresholds (mm2: runs) {thresholds}; regrade with the sealed one")
    thr = next(iter(thresholds), None)
    last_ok = 0
    for k in CONTROL_AFTER:
        c = root / "controls" / f"after_D{k:02d}.json"
        if not c.exists() and not any((root / n).is_dir() for n in expected[k:]):
            continue  # no run past this control yet
        if _control_ok(c, thr):
            last_ok = k
        else:
            for r in rows[last_ok:k]:
                r[1] = r[1] or "drift"
    out = []
    for name, reason, t, preds, tampered in rows:
        truth = {z: bool(t["zones"][z]["contaminated"]) for z in ZONES} if reason is None else {z: True for z in ZONES}
        if reason:  # unverifiable never earns credit and never counts as false-clean
            preds = {a: _unv() for a in preds}
        out.append((name, reason, truth, preds, tampered))
    return out, thr


def score(runs, arm):
    pairs = [(r[3][arm][z], r[2][z]) for r in runs for z in ZONES]
    tp, fp, fn, ok, false_clean = _counts(pairs)
    rng, per_run = random.Random(BOOT_SEED), [_counts([(r[3][arm][z], r[2][z]) for z in ZONES]) for r in runs]
    boots = []
    for _ in range(BOOT_N if runs else 0):
        s = [per_run[rng.randrange(len(per_run))] for _ in per_run]
        boots.append(f1(sum(x[0] for x in s), sum(x[1] for x in s), sum(x[2] for x in s)))
    boots.sort()
    ci = (boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots)) - 1]) if boots else (0.0, 1.0)
    return {"n_zones": len(pairs), "correct": ok, "accuracy": ok / len(pairs) if pairs else None, "accuracy_ci": wilson(ok, len(pairs)),
            "f1": f1(tp, fp, fn), "f1_boot_ci": ci, "tp": tp, "fp": fp, "fn": fn, "false_clean": false_clean}


def scoreboard(run_dirs, arms=(PRIMARY, "whole_video", "uniform_frames", "shuffled_frames"), expected=EXPECTED):
    runs, thr = load_runs(run_dirs, arms, expected)
    by = {a: score(runs, a) for a in arms}
    by[PRIOR] = score([r for r in runs if r[1] is None], PRIOR)  # verifiable runs only: a higher bar for claim B
    p, base = by[PRIMARY], by[PRIOR]
    claims = {"A_zero_false_clean": p["false_clean"] == 0,
              "B_beats_prior": p["accuracy"] is not None and p["accuracy_ci"][0] > (base["accuracy"] or 0),
              "C_shuffle_worse": by.get("shuffled_frames", {}).get("f1", 1.0) < p["f1"]}
    return {"n_runs": len(runs), "unverifiable_runs": {r[0]: r[1] for r in runs if r[1]}, "truth_threshold_mm2": thr,
            "tampered_arms": {r[0]: r[4] for r in runs if r[4]}, "arms": by, "claims": claims,
            "pass": claims["A_zero_false_clean"] and claims["B_beats_prior"]}


def markdown(sb):
    rows = ["| arm | accuracy (95% CI) | F1 (bootstrap 95% CI) | false-CLEAN |", "|---|---|---|---|"]
    for a, s in sb["arms"].items():
        acc = "n/a" if s["accuracy"] is None else f"{s['accuracy']:.2f} ({s['accuracy_ci'][0]:.2f}-{s['accuracy_ci'][1]:.2f})"
        rows.append(f"| {a} | {acc} | {s['f1']:.2f} ({s['f1_boot_ci'][0]:.2f}-{s['f1_boot_ci'][1]:.2f}) | {s['false_clean']} |")
    c = sb["claims"]
    head = (f"# Glow Check scoreboard (n = {sb['n_runs']} runs, {sb['arms'][PRIMARY]['n_zones']} zones)\n\n"
            f"A zero false-clean: {'PASS' if c['A_zero_false_clean'] else 'FAIL'} | B beats always-wrists prior: "
            f"{'PASS' if c['B_beats_prior'] else 'FAIL'} | C shuffled frames worse (reported): {'yes' if c['C_shuffle_worse'] else 'no'}\n"
            f"\nTruth threshold (every verifiable run): {sb['truth_threshold_mm2']} mm2\n")
    unv = ", ".join(f"{r} ({why})" for r, why in sb["unverifiable_runs"].items())
    unv = f"\nUNVERIFIABLE runs (count against n): {unv}\n" if unv else ""
    tam = "; ".join(f"{r}: {', '.join(a)}" for r, a in sb["tampered_arms"].items())
    tam = f"\nTampered or unsealed findings (scored unverifiable): {tam}\n" if tam else ""
    return head + unv + tam + "\n" + "\n".join(rows) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Score Glow Check runs against photo truth.")
    ap.add_argument("run_dirs", nargs="+")
    ap.add_argument("--out-dir", default="results")
    a = ap.parse_args(argv)
    sb = scoreboard(a.run_dirs)
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "glow-scoreboard.json").write_text(json.dumps(sb, indent=1))
    (out / "glow-scoreboard.md").write_text(markdown(sb))
    print(markdown(sb))
    return 0 if sb["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
