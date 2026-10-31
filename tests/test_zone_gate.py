import json

from bw.zone_gate import PRIOR, ZONES, markdown, predicted, scoreboard


def _run(tmp, name, truth_hit, pred, ordering_ok=True):
    rd = tmp / name
    rd.mkdir()
    (rd / "truth.json").write_text(json.dumps({"ordering_ok": ordering_ok, "zones": {z: {"contaminated": z in truth_hit} for z in ZONES}}))
    f = [{"panel": z, "condition": c, "confidence": 0.9, "t_s": None, "evidence": ""} for z, c in pred.items()]
    (rd / "findings.contact_crops.json").write_text(json.dumps({"findings": f}))
    return rd


def test_predicted_fails_closed():
    p = predicted([{"panel": "left wrist", "condition": "clean", "confidence": 0.3},
                   {"panel": "right wrist", "condition": "clean", "confidence": 0.9},
                   {"panel": "right wrist", "condition": "contaminated", "confidence": 0.9}])
    assert p["left wrist"] == "unverifiable" and p["right wrist"] == "unverifiable" and p["left palm"] == "unverifiable"


def test_scoreboard_math(tmp_path):
    clean = {z: "clean" for z in ZONES}
    # run 1: thumb hit predicted; run 2: palm hit missed (false clean); run 3 broken ordering
    r1 = _run(tmp_path, "D01", {"left thumb"}, {**clean, "left thumb": "contaminated"})
    r2 = _run(tmp_path, "D02", {"right palm"}, clean)
    r3 = _run(tmp_path, "D03", {"left wrist"}, clean, ordering_ok=False)
    sb = scoreboard([r1, r2, r3], arms=("contact_crops",))
    p = sb["arms"]["contact_crops"]
    assert sb["unverifiable_runs"] == ["D03"]
    assert (p["n_zones"], p["correct"], p["tp"], p["fn"], p["false_clean"]) == (24, 15, 1, 9, 1)
    assert sb["arms"][PRIOR]["correct"] == 5 + 5  # D01, D02: both wrists and the real hit wrong (5 of 8 right); D03 all wrong
    assert sb["claims"]["A_zero_false_clean"] is False and sb["pass"] is False
    assert "UNVERIFIABLE runs" in markdown(sb)
