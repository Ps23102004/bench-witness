import json
from pathlib import Path

import pytest
import yaml

from bw.ablation import wilson
from bw.car_panels import PANELS
from bw.gate import THRESH, kill_matrix, main, score_gate

SWAP = ("<0f>0<|box;x1=0;y1=0;x2=9;y2=9;w=64;h=48|>\n<1f>1<|box;x1=0;y1=0;x2=9;y2=9;w=64;h=48|>\n")
DAMAGE = {"hood": "dent", "roof": "rust", "trunk lid": "scratch"}


def make_run(root, name, *, defects, claims, planted=(), swap=False, flagged=None, frames=100):
    """defects: [(panel, cond)] real; claims: [(panel, truth_is_true)]; flagged: panels the arm flags (default real+planted)."""
    d = root / name
    d.mkdir()
    real = [{"panel": p, "condition": c} for p, c in defects]
    plant = [{"panel": p, "condition": c} for p, c in planted]
    damaged = {x["panel"]: x["condition"] for x in real}
    truth = {"panels": {p: damaged.get(p, "clean") for p in PANELS},
             "real_defects": real, "planted": plant, "glossy_panel": "roof",
             "claims": [{"idx": i, "truth": t, "panel": p, "t_s": 10.0 * i + 1} for i, (p, t) in enumerate(claims)],
             "source": {"estimator": "Shop", "signed_checklist_path": "checklists/x.pdf"}}
    (d / "truth.yaml").write_text(yaml.safe_dump(truth))
    rows = [[f, f / 10, 0, 0, 5, 5, 0.9] for f in range(frames)]
    (d / "panels.json").write_text(json.dumps({"fps": 10, "frame_size": [64, 48], "n_frames": frames, "panels": {p: rows for p in PANELS[:6]}}))
    (d / "claims.json").write_text(json.dumps([
        {"idx": i, "text": "x", "panel": p, "polarity": "ok", "t_start_s": 10.0 * i, "t_end_s": 10.0 * i + 2, "status": "mapped"}
        for i, (p, _) in enumerate(claims)]))
    (d / "ledger.sam_crops.json").write_text(json.dumps([
        {"claim_idx": i, "panel": p, "status": "SUPPORTED" if t else "CONTRADICTED"} for i, (p, t) in enumerate(claims)]))
    hit = flagged if flagged is not None else [x["panel"] for x in real + plant]
    (d / "findings.sam_crops.json").write_text(json.dumps({"findings": [
        {"panel": p, "condition": "dent", "confidence": 0.9, "t_s": 1.0, "evidence": "x"} for p in hit]}))
    (d / "sam").mkdir()
    (d / "sam" / "hood.txt").write_text(SWAP if swap else SWAP.replace("<1f>1", "<1f>0"))
    return d


def gate_pair(tmp_path, **kw):
    tmp_path = tmp_path / ("s" if kw.get("swap") else "p")
    tmp_path.mkdir()
    a = make_run(tmp_path, "c01", defects=[("hood", "dent"), ("roof", "rust")], planted=[("trunk lid", "scratch")],
                 claims=[("hood", True), ("roof", False), ("front bumper", True), ("windshield", False), ("rear bumper", True)],
                 swap=kw.get("swap", False))
    b = make_run(tmp_path, "c02", defects=[("front-left door", "dent"), ("rear-left door", "dent")],
                 claims=[("hood", True), ("roof", False), ("front bumper", True), ("windshield", False), ("rear bumper", True)])
    return [a, b]


@pytest.fixture
def gate_runs_pass(tmp_path):
    return gate_pair(tmp_path)


@pytest.fixture
def gate_runs_swap(tmp_path):
    return gate_pair(tmp_path, swap=True)


@pytest.fixture
def kill_runs(tmp_path):
    runs = []
    for i in range(4):
        defects = [("hood", "dent"), ("roof", "rust"), ("trunk lid", "scratch")] if i < 2 else [("hood", "dent"), ("roof", "rust")]
        runs.append(make_run(tmp_path, f"k{i}", defects=defects, planted=[("front bumper", "scratch")] if i < 3 else [], claims=[]))
    return runs


def test_wilson_interval():
    lo, hi = wilson(8, 10); assert 0.48 < lo < 0.50 and 0.93 < hi < 0.95
    assert wilson(0, 0) == (0.0, 1.0)


def test_gate_pass_case(gate_runs_pass):
    g = score_gate(gate_runs_pass)
    assert g["pass"] and g["fails"] == []
    assert g["c2_panel_hits"] == (5, 5) and g["c4_voice"] == (10, 10)
    assert g["c3_claims"]["false_caught"] == 4 and g["c3_claims"]["false_flags_on_true"] == 0


def test_gate_fails_on_id_swap(gate_runs_swap):
    g = score_gate(gate_runs_swap)
    assert "c1" in g["fails"] and g["c1_stability"][1] == 1 and not g["pass"]


def test_gate_fails_on_low_stability_and_missed_defects(tmp_path):
    a = make_run(tmp_path, "c01", defects=[("hood", "dent")], claims=[("hood", True)], frames=100, flagged=[])
    (a / "panels.json").write_text(json.dumps({"fps": 10, "n_frames": 100, "panels": {p: [[f, 0, 0, 0, 1, 1, 1] for f in range(50)] for p in PANELS[:4]} | {"trunk lid": [[99, 0, 0, 0, 1, 1, 1]]}}))
    g = score_gate([a])
    assert {"c1", "c2"} <= set(g["fails"]) and g["c1_stability"][0] == 0.5 and g["c2_panel_hits"] == (0, 1)


def test_gate_c3_false_flag_and_glossy(tmp_path):
    a = make_run(tmp_path, "c01", defects=[], claims=[("hood", True), ("roof", True)])
    (a / "ledger.sam_crops.json").write_text(json.dumps([
        {"claim_idx": 0, "panel": "hood", "status": "CONTRADICTED"}, {"claim_idx": 1, "panel": "roof", "status": "CONTRADICTED"}]))
    (a / "findings.sam_crops.json").write_text(json.dumps({"findings": [
        {"panel": "roof", "condition": "scratch", "confidence": 0.9}, {"panel": "roof", "condition": "scratch", "confidence": 0.3},
        {"panel": "hood", "condition": "clean", "confidence": 0.9}]}))
    c3 = score_gate([a])["c3_claims"]
    assert c3["false_flags_on_true"] == 2 and c3["glossy_flags"] == 1 and c3["false_caught"] == 0


def test_gate_c4_unmapped_claim_not_counted(tmp_path):
    a = make_run(tmp_path, "c01", defects=[], claims=[("hood", True), ("roof", True)])
    cl = json.loads((a / "claims.json").read_text())
    cl[0].update(status="unmapped", panel=None)
    cl[1]["t_start_s"] = 30.0; cl[1]["t_end_s"] = 31.0  # truth t_s=11, more than 2 s away
    (a / "claims.json").write_text(json.dumps(cl))
    assert score_gate([a])["c4_voice"] == (0, 2)


def test_kill_matrix_excludes_planted_and_counts_clean_panels(kill_runs, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    m = kill_matrix(kill_runs, arms=["sam_crops"])
    a = m["sam_crops"]
    assert a["real"]["n"] == 10 and a["real"]["k"] == 10 and a["planted"]["n"] == 3 and a["clean_panels"] >= 30
    assert a["false_flags"]["k"] == 0 and a["false_flags"]["n"] == a["clean_panels"] and a["real"]["ci"][1] == 1.0
    assert a["run_agreement"] is None
    assert (tmp_path / "results" / "kill-test.json").exists() and "sam_crops" in (tmp_path / "results" / "kill-test.md").read_text()


def test_kill_matrix_runs_majority_agreement_and_no_checklist(kill_runs, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    d = kill_runs[0]
    def f(*panels):
        return json.dumps({"findings": [{"panel": p, "condition": "dent", "confidence": 0.9} for p in panels]})
    (d / "findings.sam_crops.run1.json").write_text(f("hood", "roof", "trunk lid", "windshield"))
    (d / "findings.sam_crops.run2.json").write_text(f("hood", "roof", "trunk lid"))
    (d / "findings.sam_crops.run3.json").write_text(f("hood", "roof", "trunk lid"))
    t = yaml.safe_load((d / "truth.yaml").read_text()); t["source"]["signed_checklist_path"] = ""
    (d / "truth.yaml").write_text(yaml.safe_dump(t))
    a = kill_matrix([d], arms=["sam_crops"], out_dir=tmp_path / "o")["sam_crops"]
    assert a["false_flags"]["k"] == 0 and a["clean_panels"] == 0  # windshield flagged once of 3: minority, and no checklist
    assert 0.9 < a["run_agreement"] < 1.0


def test_main_prints_verdict(gate_runs_swap, gate_runs_pass, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main([str(p) for p in gate_runs_pass]); assert "GATE: PASS" in capsys.readouterr().out
    main([str(p) for p in gate_runs_swap]); assert "GATE: FAIL [c1]" in capsys.readouterr().out
    assert json.loads((tmp_path / "results" / "gate.json").read_text())["pass"] is False


def test_thresholds_match_protocol_text():
    text = Path("docs/walkaround-witness-protocol-v1.md").read_text()
    assert "at least 4 of 5" in text and "8 of 10" in text and THRESH["c2_min"] == 4 and THRESH["c4_min"] == 8
    assert "80%" in text and THRESH["c1_frac"] == 0.80 and "at most 1 false flag" in text and THRESH["c3_false_max"] == 1
    assert "at least 3 of the 4" in text and THRESH["c3_caught_min"] == 3


def _edit_truth(d, fn):
    t = yaml.safe_load((d / "truth.yaml").read_text()); fn(t)
    (d / "truth.yaml").write_text(yaml.safe_dump(t))


def test_c4_checks_panel_and_window_and_requires_them(tmp_path):
    a = make_run(tmp_path, "c01", defects=[], claims=[("hood", True)])
    cl = json.loads((a / "claims.json").read_text()); cl[0]["panel"] = "roof"
    (a / "claims.json").write_text(json.dumps(cl))
    assert score_gate([a])["c4_voice"] == (0, 1)  # wrong panel
    _edit_truth(a, lambda t: t["claims"][0].pop("t_s"))
    with pytest.raises(ValueError, match="claim 0"):
        score_gate([a])


def test_c3_joins_by_time_not_idx(tmp_path):
    a = make_run(tmp_path, "c01", defects=[], claims=[("hood", False)])
    cl = json.loads((a / "claims.json").read_text())  # an extra chatter turn shifts the Voice indexes
    cl = [{**cl[0], "idx": 1}]
    (a / "claims.json").write_text(json.dumps(cl))
    (a / "ledger.sam_crops.json").write_text(json.dumps([{"claim_idx": 1, "panel": "hood", "status": "CONTRADICTED"}]))
    g = score_gate([a])
    assert g["c3_claims"]["false_caught"] == 1 and g["c4_voice"] == (1, 1)


def test_c1_needs_frame_count_and_sam_files(tmp_path):
    a = make_run(tmp_path, "c01", defects=[], claims=[])
    pj = json.loads((a / "panels.json").read_text()); pj.pop("n_frames")
    (a / "panels.json").write_text(json.dumps(pj))
    with pytest.raises(ValueError, match="n_frames"):
        score_gate([a])
    pj["n_frames"] = 100; (a / "panels.json").write_text(json.dumps(pj))
    (a / "sam" / "hood.txt").unlink()
    with pytest.raises(ValueError, match="SAM"):
        score_gate([a])


def test_c2_ignores_low_confidence_findings(tmp_path):
    a = make_run(tmp_path, "c01", defects=[("hood", "dent")], claims=[], flagged=[])
    (a / "findings.sam_crops.json").write_text(json.dumps({"findings": [{"panel": "hood", "condition": "dent", "confidence": 0.05}]}))
    assert score_gate([a])["c2_panel_hits"] == (0, 1)


def test_truth_panel_typos_rejected(tmp_path):
    a = make_run(tmp_path, "c01", defects=[], claims=[])
    _edit_truth(a, lambda t: t["panels"].update({"Hood": "clean"}))
    with pytest.raises(ValueError, match="vocabulary"):
        score_gate([a])


def test_protocol_denominators_enforced(tmp_path):
    a = make_run(tmp_path, "c01", defects=[("hood", "dent")], claims=[("hood", True)])
    assert "protocol" in score_gate([a])["fails"]


def test_kill_matrix_generator_input_and_single_file_cars_not_pooled(kill_runs, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    m = kill_matrix((r for r in kill_runs), arms=["sam_crops"])
    assert m["sam_crops"]["clean_panels"] > 0 and "(4 cars" in (tmp_path / "results" / "kill-test.md").read_text()
    d = kill_runs[0]
    for i in (1, 2, 3):
        (d / f"findings.sam_crops.run{i}.json").write_text((d / "findings.sam_crops.json").read_text())
    assert kill_matrix(kill_runs, arms=["sam_crops"], out_dir=tmp_path / "o")["sam_crops"]["run_agreement"] == 1.0
