"""Glow Check scoreboard (docs/glow-protocol-v1.md section 4): per arm and the always_wrists prior, zone accuracy with a
Wilson CI, zone F1, false-CLEAN count, run-level bootstrap CI of F1, and claims A/B/C.

uv run python -m bw.zone_gate runs/D*
"""
import argparse
import json
import random
from pathlib import Path

from bw.ablation import wilson
from bw.ledger import MIN_CONFIDENCE
from bw.packs import load_pack

ZONES = load_pack("doffing").areas
PRIMARY = "contact_crops"
PRIOR = "always_wrists"
BOOT_N, BOOT_SEED = 10_000, 20261101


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


def load_runs(run_dirs, arms):
    """[(run, verifiable, truth{zone: bool}, {arm: pred})]. A run without truth or with ordering_ok false is unverifiable:
    it stays in n and every zone counts as wrong for every arm (protocol section 2)."""
    out = []
    for rd in map(Path, run_dirs):
        t = json.loads((rd / "truth.json").read_text()) if (rd / "truth.json").exists() else None
        ok = t is not None and t.get("ordering_ok") is not False
        truth = {z: bool(t["zones"][z]["contaminated"]) for z in ZONES} if t else {z: False for z in ZONES}
        preds = {PRIOR: prior()}
        for a in arms:
            p = rd / f"findings.{a}.json"
            preds[a] = predicted(json.loads(p.read_text())["findings"]) if p.exists() else {z: "unverifiable" for z in ZONES}
        if not ok:
            preds = {a: {z: "unverifiable" for z in ZONES} for a in preds}
            truth = {z: True for z in ZONES}  # unverifiable never earns credit and never counts as false-clean
        out.append((rd.name, ok, truth, preds))
    return out


def score(runs, arm):
    pairs = [(pr[arm][z], tr[z]) for _, _, tr, pr in runs for z in ZONES]
    tp, fp, fn, ok, false_clean = _counts(pairs)
    rng, per_run = random.Random(BOOT_SEED), [_counts([(pr[arm][z], tr[z]) for z in ZONES]) for _, _, tr, pr in runs]
    boots = []
    for _ in range(BOOT_N if runs else 0):
        s = [per_run[rng.randrange(len(per_run))] for _ in per_run]
        boots.append(f1(sum(x[0] for x in s), sum(x[1] for x in s), sum(x[2] for x in s)))
    boots.sort()
    ci = (boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots)) - 1]) if boots else (0.0, 1.0)
    return {"n_zones": len(pairs), "correct": ok, "accuracy": ok / len(pairs) if pairs else None, "accuracy_ci": wilson(ok, len(pairs)),
            "f1": f1(tp, fp, fn), "f1_boot_ci": ci, "tp": tp, "fp": fp, "fn": fn, "false_clean": false_clean}


def scoreboard(run_dirs, arms=(PRIMARY, "whole_video", "uniform_frames", "shuffled_frames")):
    runs = load_runs(run_dirs, arms)
    by = {a: score(runs, a) for a in (*arms, PRIOR)}
    p, base = by[PRIMARY], by[PRIOR]
    claims = {"A_zero_false_clean": p["false_clean"] == 0,
              "B_beats_prior": p["accuracy"] is not None and p["accuracy_ci"][0] > (base["accuracy"] or 0),
              "C_shuffle_worse": by.get("shuffled_frames", {}).get("f1", 1.0) < p["f1"]}
    return {"n_runs": len(runs), "unverifiable_runs": [r for r, ok, _, _ in runs if not ok], "arms": by, "claims": claims,
            "pass": claims["A_zero_false_clean"] and claims["B_beats_prior"]}


def markdown(sb):
    rows = ["| arm | accuracy (95% CI) | F1 (bootstrap 95% CI) | false-CLEAN |", "|---|---|---|---|"]
    for a, s in sb["arms"].items():
        acc = "n/a" if s["accuracy"] is None else f"{s['accuracy']:.2f} ({s['accuracy_ci'][0]:.2f}-{s['accuracy_ci'][1]:.2f})"
        rows.append(f"| {a} | {acc} | {s['f1']:.2f} ({s['f1_boot_ci'][0]:.2f}-{s['f1_boot_ci'][1]:.2f}) | {s['false_clean']} |")
    c = sb["claims"]
    head = (f"# Glow Check scoreboard (n = {sb['n_runs']} runs, {sb['arms'][PRIMARY]['n_zones']} zones)\n\n"
            f"A zero false-clean: {'PASS' if c['A_zero_false_clean'] else 'FAIL'} | B beats always-wrists prior: "
            f"{'PASS' if c['B_beats_prior'] else 'FAIL'} | C shuffled frames worse (reported): {'yes' if c['C_shuffle_worse'] else 'no'}\n")
    unv = f"\nUNVERIFIABLE runs (count against n): {', '.join(sb['unverifiable_runs'])}\n" if sb["unverifiable_runs"] else ""
    return head + unv + "\n" + "\n".join(rows) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Score Glow Check runs against UV truth.")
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
