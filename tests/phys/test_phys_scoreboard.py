import json
import math
import re
import subprocess

import numpy as np
import pytest
from scipy import stats

from bw.phys import scoreboard as sb
from bw.phys.fit import predict_pendulum_period
from bw.seal import seal

LAT, ELEV, DIAM = 40.7, 10, 40.0
R = DIAM / 2000
G_REF = 9.7803253359 * (1 + 0.00193185265241 * math.sin(math.radians(LAT)) ** 2) / math.sqrt(
    1 - 0.00669437999013 * math.sin(math.radians(LAT)) ** 2) - 3.086e-6 * ELEV
GIT = {"commit": "abc123", "dirty": False, "dirty_paths": []}
LENGTHS = {"P1": 0.30, "P2": 0.50, "P3": 0.75, "P4": 1.00, "P5": 0.60}  # tape lengths; data-file L adds the ball radius


def L_of(cid):
    return LENGTHS[cid] + R


def data_md(lengths=LENGTHS, t_pred="<<FILL>>", header=None):
    head = header or (f"Site: latitude (0.1 deg) {LAT}, elevation (m) {ELEV}. Phone model, tripod yes/no Pixel, yes. "
                      f"Ball: mass (g) 45, diameter (mm) {DIAM:g}. Card: 85.6 mm. Scale card placement and distance to camera wall, 1.5 m.")
    rows = ["| id | system | pivot-to-ball-top length (m) | mass (kg) | fps | resolution | camera distance (m) | trim start-end (s) | raw sha256 | filmed (time) | note |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
            "| P0 | pilot pendulum 0.5 m | 0.500 | | 30 | | | | | | PILOT |",
            "| F0 | pilot drop | | | 60 | | | | | | PILOT |"]
    for cid in ("P1", "P2", "P3", "P4", "P5"):
        L = lengths.get(cid)
        note = f"T_pred (s) committed first: {t_pred}" if cid == "P5" else ""
        rows.append(f"| {cid} | pendulum | {'<<FILL>>' if L is None else L} | | 30 | | | | | | {note} |")
    rows += ["| F1 | drop | | | 60 | | | | | | exploratory |", "| F2 | drop | <<FILL>> | | 60 | | | | | | exploratory |"]
    return head + "\n\nCommit each row BEFORE running that clip.\n\n" + "\n".join(rows) + "\n\nRe-takes: none\n"


def fit_doc(g, T=1.1, A=0.05, L=0.5, dur=12.0, se=0.02, length_m="L", extra=None):
    """fits.json with the keys the scoreboard reads: damped_pendulum.derived {g, T, A}, context {length_m, duration_s}."""
    row = {"model": "damped_pendulum", "k": 6, "n": 100, "aic": -100.0, "delta_aic": 0.0, "prior": 0,
           "derived": {"g": {"value": g, "se": se, "unit": "m/s^2"}, "T": {"value": T, "se": 0.001, "unit": "s"},
                       "A": {"value": A, "se": 0.001, "unit": "m"}}}
    ctx = {"length_m": L if length_m == "L" else length_m, "duration_s": dur}
    return {"scale": {}, "context": ctx, "choice": {"chosen_model": "damped_pendulum", "source": "lowest_aic"}, "fits": [row] + (extra or [])}


def put(runs, cid, doc, sub="measure"):
    p = runs / cid / sub / "fits.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc))


def good(cid, e=0.0, **kw):
    return fit_doc(G_REF * (1 + e), L=L_of(cid), T=predict_pendulum_period(L_of(cid), G_REF * (1 + e)), A=0.02, **kw)


@pytest.fixture
def env(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    data = tmp_path / "phys-data.md"
    proto, sealfile = tmp_path / "proto.md", tmp_path / "proto.sha256"
    proto.write_text("rules\n")
    seal(proto, sealfile)

    def build(text=None, spend=None, **kw):
        data.write_text(text if text is not None else data_md())
        return sb.build(data, runs, spend or tmp_path / "spend.jsonl", git=GIT, protocol=(proto, sealfile), **kw)
    build.runs, build.data, build.proto, build.seal, build.tmp = runs, data, proto, sealfile, tmp_path
    return build


def clip(board, cid):
    return next(c for c in board["clips"] if c["id"] == cid)


def test_g_ref_somigliana():
    assert sb.g_ref(LAT, ELEV) == pytest.approx(G_REF, abs=1e-9)
    assert sb.g_ref(0.0, 0) == pytest.approx(9.7803253359)
    assert sb.g_ref(45.0, 0) == pytest.approx(9.8061992, abs=2e-6)  # standard value at 45 degrees


def test_parse_data_tolerates_fill(env):
    d = sb.parse_data(data_md())
    assert (d["latitude"], d["elevation"], d["diameter_mm"]) == (LAT, ELEV, DIAM)
    ids = [c["id"] for c in d["clips"]]
    assert ids == ["P0", "F0", "P1", "P2", "P3", "P4", "P5", "F1", "F2"]
    by = {c["id"]: c for c in d["clips"]}
    assert by["P2"]["length_m"] == 0.5 and by["F2"]["length_m"] is None and by["F1"]["length_m"] is None
    assert "PILOT" in by["P0"]["note"]


def test_site_fill_is_an_error(env):
    with pytest.raises(SystemExit, match="latitude"):
        env(data_md(header="Site: latitude (0.1 deg) <<FILL>>, elevation (m) 10. Ball: mass (g) 45, diameter (mm) 40."))


def test_all_four_pass_and_headline(env):
    for cid, e in zip(("P1", "P2", "P3", "P4"), (0.01, -0.02, 0.0, 0.025)):
        put(env.runs, cid, good(cid, e))
    g_hat = np.mean([G_REF * 1.01, G_REF * 1.025])
    T_pred = predict_pendulum_period(L_of("P5"), g_hat)
    put(env.runs, "P5", fit_doc(9.8, T=T_pred * 1.01, L=L_of("P5"), A=0.02))
    b = env(data_md(t_pred=f"{T_pred:.6f}"))
    A, D = b["claims"]["A"], b["claims"]["D"]
    assert A["verdict"] == "PASS" and A["passes"] == 4 and A["n"] == 4
    assert D["verdict"] == "PASS" and D["error"] == pytest.approx(0.01, abs=2e-4)
    assert D["T_pred"] == pytest.approx(T_pred) and D["g_hat"] == pytest.approx(g_hat)
    assert b["headline"] == "g recovered within 3% on 4 clips; held-out period predicted within 2% (n = 4 and 1)"
    assert clip(b, "P2")["e"] == pytest.approx(-0.02)
    assert clip(b, "P1")["status"] == "pass"


def test_clip_fails_over_three_percent(env):
    for cid, e in zip(("P1", "P2", "P3", "P4"), (0.0, 0.0, -0.031, 0.0)):
        put(env.runs, cid, good(cid, e))
    b = env()
    assert clip(b, "P3")["status"] == "fail"
    assert b["claims"]["A"]["verdict"] == "FAIL" and b["claims"]["A"]["passes"] == 3
    assert "accurate" not in b["headline"] and "3 of 4" in b["headline"] and "P3" in b["headline"]
    assert re.search(r"\(n = [^)]+\)$", b["headline"])


@pytest.mark.parametrize("kw, reason", [
    (dict(A=0.2), "amplitude"),                    # A/L = 0.2/0.31 > 0.17
    (dict(dur=4.0, T=1.0), "swings"),              # 4 swings < 5
    (dict(length_m=0.3215), "length"),             # differs from data-file L (0.32) by more than 1 mm
    (dict(length_m=None), "length"),               # run without --length-m
])
def test_unverifiable_reasons_count_as_fail(env, kw, reason):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    doc = fit_doc(G_REF, L=L_of("P1"), **{"T": 1.0, "A": 0.02, **kw})
    put(env.runs, "P1", doc)
    b = env()
    c = clip(b, "P1")
    assert c["status"] == "UNVERIFIABLE" and any(reason in r for r in c["reasons"])
    assert b["claims"]["A"]["passes"] == 3 and b["claims"]["A"]["verdict"] == "FAIL"
    assert "UNVERIFIABLE" in b["headline"]
    assert c in b["clips"]


def test_length_within_one_mm_is_fine(env):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    put(env.runs, "P1", fit_doc(G_REF, L=L_of("P1"), T=1.0, A=0.02, length_m=L_of("P1") + 0.0009))
    assert clip(env(), "P1")["status"] == "pass"


def test_amplitude_boundary_is_protocol_limit(env):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    L = L_of("P1")
    put(env.runs, "P1", fit_doc(G_REF, L=L, T=1.0, A=0.17 * L))  # exactly 10 degrees by the protocol's A/L rule: allowed
    assert clip(env(), "P1")["status"] == "pass"
    put(env.runs, "P1", fit_doc(G_REF, L=L, T=1.0, A=0.1701 * L))
    assert clip(env(), "P1")["status"] == "UNVERIFIABLE"


def test_missing_fits_is_unverifiable(env):
    for cid in ("P1", "P2", "P3"):
        put(env.runs, cid, good(cid))
    b = env()
    assert clip(b, "P4")["status"] == "UNVERIFIABLE" and "fits.json missing" in clip(b, "P4")["reasons"][0]
    assert b["claims"]["A"]["passes"] == 3 and b["claims"]["A"]["verdict"] == "FAIL"


def test_no_data_row_makes_claim_not_tested_but_clip_listed(env):
    for cid in ("P1", "P2", "P3"):
        put(env.runs, cid, good(cid))
    b = env(data_md(lengths={k: v for k, v in LENGTHS.items() if k != "P4"}))
    assert clip(b, "P4")["status"] == "no data"
    assert b["claims"]["A"]["verdict"] == "not tested" and b["claims"]["A"]["k"] == 3
    assert "not tested (n = 3, needed 4)" in b["headline"]
    assert {c["id"] for c in b["clips"]} == {"P0", "F0", "P1", "P2", "P3", "P4", "P5", "F1", "F2"}


def test_pilot_rows_listed_never_counted(env):
    b = env()
    assert clip(b, "P0")["status"] == "PILOT" and clip(b, "F0")["status"] == "PILOT"
    assert b["claims"]["A"]["n"] == 4 and all(c["id"] in ("P1", "P2", "P3", "P4") for c in b["claims"]["A"]["clips"])


def test_error_budget_and_t_interval(env):
    es = [0.01, -0.02, 0.03, 0.0]
    for cid, e in zip(("P1", "P2", "P3", "P4"), es):
        put(env.runs, cid, good(cid, e, se=0.05))
    b = env()
    A = b["claims"]["A"]
    s = np.std(es, ddof=1)
    assert stats.t.ppf(0.975, 3) == pytest.approx(3.182, abs=5e-4)
    assert A["mean_e"] == pytest.approx(np.mean(es))
    assert A["t_crit"] == pytest.approx(3.182, abs=5e-4)
    assert A["ci_half"] == pytest.approx(3.182 * s / 2, rel=2e-3)
    c = clip(b, "P2")
    g = G_REF * 0.98
    assert c["g_se_comb"] == pytest.approx(math.hypot(0.05, g * 0.003 / L_of("P2")))
    theta = math.asin(0.02 / L_of("P2"))
    assert c["bias"] == pytest.approx(-(theta**2 / 8 + 2 * R**2 / (5 * L_of("P2") ** 2)))


def test_claim_d_not_tested_without_g(env):
    put(env.runs, "P1", good("P1"))
    b = env()
    D = b["claims"]["D"]
    assert D["verdict"] == "not tested" and "not tested (n = 0, needed 1)" in b["headline"]


def test_claim_d_fail(env):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    T_pred = predict_pendulum_period(L_of("P5"), G_REF)
    put(env.runs, "P5", fit_doc(9.8, T=T_pred * 1.03, L=L_of("P5")))
    b = env(data_md(t_pred=f"{T_pred:.6f}"))
    D = b["claims"]["D"]
    assert D["verdict"] == "FAIL" and D["error"] == pytest.approx(0.03, abs=1e-3)
    assert "Claim A" in b["headline"] and "Claim D" in b["headline"] and b["headline"].endswith("(n = 1)")


@pytest.mark.parametrize("t_pred", ["<<FILL>>", "1.0000"])
def test_claim_d_unverifiable_when_committed_t_pred_differs(env, t_pred):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    T = predict_pendulum_period(L_of("P5"), G_REF)
    put(env.runs, "P5", fit_doc(9.8, T=T, L=L_of("P5")))
    D = env(data_md(t_pred=t_pred))["claims"]["D"]
    assert D["verdict"] == "UNVERIFIABLE" and "T_pred" in D["reasons"][0]


def test_claim_d_tolerates_tiny_t_pred_rounding(env):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    T = predict_pendulum_period(L_of("P5"), G_REF)
    put(env.runs, "P5", fit_doc(9.8, T=T, L=L_of("P5")))
    assert env(data_md(t_pred=f"{T * 1.0005:.5f}"))["claims"]["D"]["verdict"] == "PASS"


def test_claim_d_unverifiable_without_p5_fits(env):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    T = predict_pendulum_period(L_of("P5"), G_REF)
    D = env(data_md(t_pred=f"{T:.6f}"))["claims"]["D"]
    assert D["verdict"] == "UNVERIFIABLE" and "fits.json missing" in " ".join(D["reasons"])


def _model(name, aic):
    return {"model": name, "k": 4, "n": 100, "aic": aic, "delta_aic": 0.0, "prior": 0, "derived": {}}


def test_exploratory_model_choice(env):
    put(env.runs, "P2", {"choice": {"chosen_model": "damped_pendulum", "source": "wonder"}, "context": {},
                         "fits": [_model("free_fall", -10.0), _model("damped_pendulum", -50.0)]}, "blind")
    put(env.runs, "P3", {"choice": {"chosen_model": "projectile", "source": "wonder"}, "context": {},
                         "fits": [_model("damped_pendulum", -90.0), _model("projectile", -80.0)]}, "blind")
    b = env()
    mc = {r["id"]: r for r in b["exploratory"]["model_choice"]}
    assert set(mc) == {"P2", "P3"}  # drops are not part of the protocol
    assert mc["P2"]["agree"] is True and mc["P3"]["agree"] is False
    assert mc["P3"]["wonder"] == "projectile" and mc["P3"]["lowest_aic"] == "damped_pendulum"
    md = sb.render_md(b)
    assert "EXPLORATORY" in md and "no pass or fail" in md.lower()


def test_exploratory_scale_card_vs_nocard(env):
    ff = lambda g: {"model": "free_fall", "k": 4, "n": 50, "aic": 0, "delta_aic": 0, "prior": 0, "derived": {"g": {"value": g, "se": 0.1, "unit": "m/s^2"}}}
    put(env.runs, "F1", {"choice": {}, "context": {}, "fits": [ff(9.8)]})
    put(env.runs, "F1", {"choice": {}, "context": {}, "fits": [ff(10.8)]}, "nocard")
    put(env.runs, "P2", good("P2"))
    put(env.runs, "P2", fit_doc(G_REF * 1.02, L=L_of("P2"), A=0.02, T=1.0), "nocard")  # a pendulum must not move with scale
    b = env()
    sc = {r["id"]: r for r in b["exploratory"]["scale"]}
    assert sc["F1"]["g_card"] == 9.8 and sc["F1"]["g_nocard"] == 10.8 and sc["F1"]["bug"] is False
    assert sc["F1"]["diff"] == pytest.approx(1.0 / 9.8)
    assert sc["P2"]["bug"] is True
    assert "BUG" in sb.render_md(b)


def test_exploratory_cost_per_clip(env):
    spend = env.tmp / "spend.jsonl"
    lines = [
        {"model": "sam-3.1", "usage": {"video_frames_processed": 400}, "cost_usd": 0.08, "note": "runs/P1/sam-input.mp4 orange ball"},
        {"model": "sam-3.1", "usage": {"video_frames_processed": 400}, "cost_usd": 0.08, "note": "/abs/x/runs/P1/sam-input.mp4 credit card"},
        {"model": "muse-wonder-1.0", "usage": {"input_tokens": 1000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 400}},
         "cost_usd": 0.01, "note": "phys judge runs/P2/measure"},
        {"model": "sam-3.1", "usage": {"video_frames_processed": 50}, "cost_usd": 0.01, "note": "smoke test"},
    ]
    spend.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    b = env(spend=spend)
    cost = b["exploratory"]["cost"]
    assert cost["clips"]["P1"]["usd"] == pytest.approx(0.16) and cost["clips"]["P1"]["calls"] == 2
    assert cost["clips"]["P2"]["cached_tokens"] == 400 and cost["clips"]["P2"]["input_tokens"] == 1000
    assert cost["unattributed_usd"] == pytest.approx(0.01) and cost["total_usd"] == pytest.approx(0.18)


def test_deviation_banner(env):
    b = env()
    assert b["deviation"] is None and "DEVIATION" not in sb.render_md(b)
    env.proto.write_text("rules changed\n")
    b = env()
    assert b["deviation"] and "DEVIATION" in sb.render_md(b)
    env.seal.unlink()
    assert "DEVIATION" in sb.render_md(env())


def test_git_state(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("1")
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"}
    subprocess.run(["git", "add", "a.txt"], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "x"], cwd=tmp_path, check=True, env=env)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    s = sb.git_state(tmp_path)
    assert s["commit"] == head and s["dirty"] is False
    (tmp_path / "a.txt").write_text("2")
    (tmp_path / "runs").mkdir()
    (tmp_path / "runs" / "phys-scoreboard.md").write_text("old output")
    s = sb.git_state(tmp_path)
    assert s["dirty"] is True and s["dirty_paths"] == ["a.txt"]  # the scoreboard's own outputs do not count


def test_cli_writes_both_files(env, capsys):
    for cid in ("P1", "P2", "P3", "P4"):
        put(env.runs, cid, good(cid))
    env.data.write_text(data_md())
    sb.main(["--data", str(env.data), "--runs", str(env.runs), "--spend", str(env.tmp / "spend.jsonl")])
    j = json.loads((env.runs / "phys-scoreboard.json").read_text())
    md = (env.runs / "phys-scoreboard.md").read_text()
    assert j["claims"]["A"]["passes"] == 4 and j["git"]["commit"]
    assert j["headline"] in md and "g_ref" in md and j["headline"] in capsys.readouterr().out


# ---- exploratory: glasses clips G1, G2 -------------------------------------------------------------------------------

def with_glasses(tape=0.5):
    rows = "\n".join(f"| {cid} | glasses | {tape} | | 30 | | | | | | exploratory |" for cid in ("G1", "G2"))
    return data_md().replace("exploratory |\n\nRe-takes", f"exploratory |\n{rows}\n\nRe-takes")


def glasses_doc(e, mode="glasses-stabilized", found=96.5, zoom=4.2, **kw):
    L = 0.5 + R
    doc = fit_doc(G_REF * (1 + e), L=L, T=predict_pendulum_period(L, G_REF * (1 + e)), A=0.02, se=0.05, **kw)
    doc["context"]["capture"] = {"mode": mode, "stabilized": mode != "tripod", "card_frames_found_pct": found, "max_card_scale_change_pct": zoom}
    return doc


def test_glasses_rows_report_error_se_and_capture_next_to_tripod_errors(env):
    for cid, e in (("P1", 0.004), ("P2", -0.01), ("P3", 0.002), ("P4", 0.008)):
        put(env.runs, cid, good(cid, e=e))
    put(env.runs, "G1", glasses_doc(0.02))
    put(env.runs, "G2", glasses_doc(-0.07, found=88.0, zoom=9.1))
    b = env(with_glasses())
    gl = {r["id"]: r for r in b["exploratory"]["glasses"]["clips"]}
    assert set(gl) == {"G1", "G2"}
    assert gl["G1"]["g"] == pytest.approx(G_REF * 1.02) and gl["G1"]["e"] == pytest.approx(0.02)
    assert gl["G1"]["e_se"] == pytest.approx(math.hypot(0.05, G_REF * 1.02 * sb.SIGMA_L_M / (0.5 + R)) / G_REF)
    assert gl["G2"]["e"] == pytest.approx(-0.07) and gl["G2"]["capture"]["card_frames_found_pct"] == 88.0
    assert "status" not in gl["G2"] and "pass" not in json.dumps(gl).lower()  # no verdict on exploratory clips
    tri = {r["id"]: r["e"] for r in b["exploratory"]["glasses"]["tripod"]}
    assert tri == pytest.approx({"P1": 0.004, "P2": -0.01, "P3": 0.002, "P4": 0.008})
    md = sb.render_md(b)
    sect = md.split("### Glasses")[1].split("### ")[0]
    assert "larger error is expected; a failure is reported" in sect.lower()
    assert "G1" in sect and "G2" in sect and "+2.00%" in sect and "-7.00%" in sect and "88.0" in sect and "P4" in sect
    # the glasses clips are not claim clips
    assert b["claims"]["A"]["n"] == 4 and clip(b, "G1")["status"] == "listed (no claim)"


def test_glasses_failed_or_missing_run_is_reported_not_hidden(env):
    put(env.runs, "G1", glasses_doc(0.5, length_m=0.9))  # run used the wrong length
    b = env(with_glasses())
    gl = {r["id"]: r for r in b["exploratory"]["glasses"]["clips"]}
    assert gl["G1"]["reasons"] and "length" in gl["G1"]["reasons"][0]
    assert gl["G2"]["g"] is None and gl["G2"]["reasons"] == ["fits.json missing (the run failed or was not made)"]
    md = sb.render_md(b)
    assert "fits.json missing" in md


def test_glasses_section_when_no_g_rows(env):
    b = env()
    assert b["exploratory"]["glasses"]["clips"] == []
    assert "No glasses clips (G1, G2)" in sb.render_md(b)
