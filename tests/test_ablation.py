import json

import pytest
import yaml

from bw.ablation import load_labels, run_ablation, score


def dev(code, step, t=None):
    return {"code": code, "step": step, "t_s": t, "evidence": "x"}


def make_run(root, name, labels, verdicts):
    d = root / name
    d.mkdir(parents=True)
    (d / "labels.yaml").write_text(yaml.safe_dump({"run": name, "deviations": labels}))
    for arm, devs in verdicts.items():
        (d / f"verdict.{arm}.json").write_text(json.dumps({"steps": [], "deviations": devs}))
    return d


LAB = [{"code": "SKIP_MIX", "step": 8, "t_start_s": 70.0}, {"code": "TIP_REUSE", "step": 9, "t_start_s": 80.0}]


def test_score_catch_miss_false_flag_and_t_err(tmp_path):
    d = make_run(tmp_path, "r01", LAB, {})
    s = score({"deviations": [dev("SKIP_MIX", 8, 72.5), dev("NO_GLOVES", 1, 0.0)]}, load_labels(d))
    assert [c["code"] for c in s["catches"]] == ["SKIP_MIX"]
    assert [m["code"] for m in s["misses"]] == ["TIP_REUSE"]
    assert [f["code"] for f in s["false_flags"]] == ["NO_GLOVES"]
    assert s["t_err"] == [pytest.approx(2.5)]


def test_false_flag_on_clean_run(tmp_path):
    d = make_run(tmp_path, "r02", [], {})
    s = score({"deviations": [dev("SKIP_MIX", 8, 70.0)]}, load_labels(d))
    assert len(s["false_flags"]) == 1 and not s["catches"] and not s["misses"]


def run(tmp_path, vo, ev, clean_vo=(), clean_ev=()):
    r1 = make_run(tmp_path, "r01", LAB, {"video_only": vo, "events": ev})
    r2 = make_run(tmp_path, "r02", [], {"video_only": list(clean_vo), "events": list(clean_ev)})
    (tmp_path / "spend.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in [
            {"model": "m", "cost_usd": 0.5, "note": "judge events video.mp4"},  # exact judge.py note
            {"model": "m", "cost_usd": 0.25, "note": "judge video_only video.mp4"},
            {"model": "m", "cost_usd": 0.1, "note": "judge events runs/r01/video.mp4"},
            {"model": "m", "cost_usd": 9.0, "note": "judge events runs/r12/video.mp4"},  # unscored run
            {"model": "sam-3.1", "cost_usd": 0.2, "note": "runs/r01/video.mp4 red tube"}]))
    return run_ablation([r1, r2], out_dir=tmp_path / "results", spend_path=tmp_path / "spend.jsonl")


def test_gate_1_pass(tmp_path):
    res = run(tmp_path, [dev("SKIP_MIX", 8, 71.0)], [dev("SKIP_MIX", 8, 71.0), dev("TIP_REUSE", 9, 79.0)])
    assert res["gate_1"]["pass"] and res["gate_1"]["events_only_catches"] == ["r01:TIP_REUSE@9"]
    md = (tmp_path / "results" / "scoreboard.md").read_text()
    assert "| events | 2 | 0 | 0 |" in md and "| video_only | 1 | 1 | 0 |" in md
    assert "Gate 1 over r01,r02: PASS" in md
    assert res["totals"]["events"]["cost_usd"] == 0.8 and res["totals"]["video_only"]["cost_usd"] == 0.25
    assert (tmp_path / "results" / "scoreboard.json").exists()


def test_gate_1_fail_on_extra_false_flag(tmp_path):
    res = run(tmp_path, [dev("SKIP_MIX", 8, 71.0)], [dev("SKIP_MIX", 8), dev("TIP_REUSE", 9)], clean_ev=[dev("SKIP_TUBE", 3)])
    assert not res["gate_1"]["pass"] and res["gate_1"]["false_flags_events"] == 1
    assert "Gate 1 over r01,r02: FAIL" in (tmp_path / "results" / "scoreboard.md").read_text()


def test_gate_1_fail_without_new_catch(tmp_path):
    res = run(tmp_path, [dev("SKIP_MIX", 8)], [dev("SKIP_MIX", 8)])
    assert not res["gate_1"]["pass"]


def test_judge_fn_fills_missing_verdict(tmp_path):
    r = make_run(tmp_path, "r01", LAB, {"video_only": []})
    res = run_ablation([r], judge_fn=lambda rd, arm: {"deviations": [dev("SKIP_MIX", 8)]},
                       out_dir=tmp_path / "o", spend_path=tmp_path / "none.jsonl")
    assert res["totals"]["events"]["catches"] == 1
    with pytest.raises(FileNotFoundError):
        run_ablation([r], out_dir=tmp_path / "o", spend_path=tmp_path / "none.jsonl")


def test_gate_1_uses_first_four_runs_only(tmp_path):
    runs = [make_run(tmp_path, f"r0{i}", LAB, {"video_only": [dev("SKIP_MIX", 8)], "events": [dev("SKIP_MIX", 8)]}) for i in range(1, 5)]
    runs.append(make_run(tmp_path, "r05", LAB, {"video_only": [], "events": [dev("SKIP_MIX", 8)]}))
    res = run_ablation(runs, out_dir=tmp_path / "o", spend_path=tmp_path / "none.jsonl")
    assert res["gate_1"]["runs"] == ["r01", "r02", "r03", "r04"] and not res["gate_1"]["pass"]


def test_bad_labels_raise(tmp_path):
    for labs in (LAB + LAB[:1], [{"code": "NO_GLOVES"}]):
        d = make_run(tmp_path, f"x{len(labs)}", labs, {})
        with pytest.raises(ValueError):
            load_labels(d)
