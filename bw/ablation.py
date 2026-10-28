"""Score judge verdicts against hand labels, per arm, and decide gate 1."""
import argparse
import json
from pathlib import Path

import yaml

from bw.spend import SPEND_PATH


def load_labels(run_dir):
    labels = yaml.safe_load((Path(run_dir) / "labels.yaml").read_text()) or {}
    labels["deviations"] = labels.get("deviations") or []
    seen = set()
    for d in labels["deviations"]:
        if "code" not in d or "step" not in d:
            raise ValueError(f"{run_dir}/labels.yaml: label needs code and step: {d}")
        if (d["code"], d["step"]) in seen:
            raise ValueError(f"{run_dir}/labels.yaml: duplicate label {d['code']} step {d['step']}")
        seen.add((d["code"], d["step"]))
    return labels


def score(verdict, labels):
    """A catch matches a label on (code, step); anything else the verdict flags is a false flag."""
    want = {(d["code"], d["step"]): d for d in labels["deviations"]}
    catches, false_flags, t_err, seen = [], [], [], set()
    for d in verdict.get("deviations", []):
        key = (d["code"], d["step"])
        if key not in want:
            false_flags.append(d)
        elif key not in seen:
            seen.add(key)
            catches.append(d)
            t0 = want[key].get("t_start_s")
            if t0 is not None and d.get("t_s") is not None:
                t_err.append(abs(d["t_s"] - t0))
    misses = [l for k, l in want.items() if k not in seen]
    return {"catches": catches, "misses": misses, "false_flags": false_flags, "t_err": t_err}


def _spend_by_arm(spend_path, arms, run_names):
    """Sum spend.jsonl cost per arm. Judge notes are "judge {arm} {video path}"; SAM notes are
    "{video path} {concept}" with model sam-3.1 and count toward the events arm. When the path
    has a run dir it must be a scored run; a bare "video.mp4" carries no run, so it counts."""
    totals = dict.fromkeys(arms, 0.0)
    p = Path(spend_path)
    if not p.exists():
        return totals
    for line in p.read_text().splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        tok = (rec.get("note") or "").split()
        if rec.get("model") == "sam-3.1" and tok:
            arm, run = "events", Path(tok[0]).parent.name
        elif len(tok) >= 3 and tok[0] == "judge":
            arm, run = tok[1], Path(tok[2]).parent.name
        else:
            continue
        if arm in totals and (not run or run in run_names):
            totals[arm] += rec["cost_usd"]
    return totals


def wilson(k, n, z=1.96):
    """95% Wilson score interval for k successes in n trials; (0, 1) when n == 0."""
    if n <= 0:
        return 0.0, 1.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / d
    return max(0.0, c - h), min(1.0, c + h)


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _key(d):
    return (d["code"], d["step"])


def run_ablation(run_dirs, arms=("video_only", "events"), judge_fn=None, out_dir="results", spend_path=SPEND_PATH):
    run_dirs = [Path(r) for r in run_dirs]
    runs = {}
    for rd in run_dirs:
        labels = load_labels(rd)
        runs[rd.name] = {}
        for arm in arms:
            vp = rd / f"verdict.{arm}.json"
            if vp.exists():
                verdict = json.loads(vp.read_text())
            elif judge_fn is not None:
                verdict = judge_fn(rd, arm)
            else:
                raise FileNotFoundError(f"{vp} missing and no judge_fn given")
            s = score(verdict, labels)
            s["mean_t_err"] = _mean(s["t_err"])
            runs[rd.name][arm] = s
    totals = {}
    for arm in arms:
        rows = [runs[r][arm] for r in runs]
        totals[arm] = {
            "catches": sum(len(x["catches"]) for x in rows),
            "misses": sum(len(x["misses"]) for x in rows),
            "false_flags": sum(len(x["false_flags"]) for x in rows),
            "mean_t_err": _mean([e for x in rows for e in x["t_err"]]),
        }
    for arm, c in _spend_by_arm(spend_path, arms, list(runs)).items():
        totals[arm]["cost_usd"] = round(c, 4)
    result = {"runs": runs, "totals": totals}
    if "video_only" in arms and "events" in arms:
        result["gate_1"] = _gate_1({k: runs[k] for k in sorted(runs)[:4]})  # spec: first 4 runs
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "scoreboard.json").write_text(json.dumps(result, indent=2, default=str))
    (out / "scoreboard.md").write_text(_markdown(result, arms))
    return result


def _gate_1(runs):
    """PASS: events catches >=1 label on a run that video_only missed, and events false flags <= video_only."""
    extra = []
    for name, r in runs.items():
        base = {_key(d) for d in r["video_only"]["catches"]}
        extra += [f"{name}:{c}@{s}" for c, s in (_key(d) for d in r["events"]["catches"]) if (c, s) not in base]
    ff_ev = sum(len(r["events"]["false_flags"]) for r in runs.values())
    ff_vo = sum(len(r["video_only"]["false_flags"]) for r in runs.values())
    return {"runs": list(runs), "pass": bool(extra) and ff_ev <= ff_vo, "events_only_catches": extra,
            "false_flags_events": ff_ev, "false_flags_video_only": ff_vo}


def _fmt(x, f="{:.1f}"):
    return "-" if x is None else f.format(x)


def _markdown(result, arms):
    lines = ["# Scoreboard", "", "## Per run", "", "| run | arm | catches | misses | false flags | mean t_err (s) |", "|---|---|---|---|---|---|"]
    for name, by_arm in result["runs"].items():
        for arm in arms:
            s = by_arm[arm]
            lines.append(f"| {name} | {arm} | {len(s['catches'])} | {len(s['misses'])} | {len(s['false_flags'])} | {_fmt(s['mean_t_err'])} |")
    lines += ["", "## Totals", "", "| arm | catches | misses | false flags | mean t_err (s) | cost (USD) |", "|---|---|---|---|---|---|"]
    for arm in arms:
        t = result["totals"][arm]
        lines.append(f"| {arm} | {t['catches']} | {t['misses']} | {t['false_flags']} | {_fmt(t['mean_t_err'])} | {_fmt(t.get('cost_usd'), '{:.2f}')} |")
    if "gate_1" in result:
        g = result["gate_1"]
        lines += ["", "## Gate 1", "", gate_line(g)]
    return "\n".join(lines) + "\n"


def gate_line(g):
    return (f"Gate 1 over {','.join(g['runs'])}: {'PASS' if g['pass'] else 'FAIL'} "
            f"(events-only catches: {len(g['events_only_catches'])} {g['events_only_catches']}; "
            f"false flags events={g['false_flags_events']} video_only={g['false_flags_video_only']})")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--arms", nargs="+", default=["video_only", "events"])
    ap.add_argument("--out", default="results")
    ap.add_argument("--spend-log", default=SPEND_PATH)
    a = ap.parse_args(argv)
    run_ablation(a.runs, tuple(a.arms), out_dir=a.out, spend_path=a.spend_log)
    print((Path(a.out) / "scoreboard.md").read_text())


if __name__ == "__main__":
    main()
