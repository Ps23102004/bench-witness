import json
import subprocess

import pytest

from bw.predict import predict
from bw.zone_gate import ZONES


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for k, v in (("user.email", "t@t"), ("user.name", "t")):
        subprocess.run(["git", "-C", str(tmp_path), "config", k, v], check=True)
    (tmp_path / "other.txt").write_text("x")
    subprocess.run(["git", "-C", str(tmp_path), "add", "other.txt"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-qm", "init"], check=True)
    (tmp_path / "other.txt").write_text("staged change")
    subprocess.run(["git", "-C", str(tmp_path), "add", "other.txt"], check=True)
    rd = tmp_path / "runs" / "D01"
    rd.mkdir(parents=True)
    f = [{"panel": "left thumb", "condition": "contaminated", "confidence": 0.9, "t_s": 3.1, "evidence": "cuff"}]
    (rd / "findings.contact_crops.json").write_text(json.dumps({"findings": f}))
    return tmp_path, rd


def test_commit_only_prediction_and_card(repo):
    root, rd = repo
    p = predict(rd)
    assert p["zones"]["left thumb"] == "contaminated" and sum(c == "unverifiable" for c in p["zones"].values()) == len(ZONES) - 1
    files = subprocess.run(["git", "-C", str(root), "show", "--name-only", "--format=", "HEAD"], capture_output=True, text=True).stdout.split()
    assert sorted(files) == ["runs/D01/findings.contact_crops.json", "runs/D01/prediction.json"]  # the staged other.txt was not swept in
    assert (rd / "card.png").exists()


def test_refuses_after_uv_photo(repo):
    _, rd = repo
    (rd / "uv_back.jpg").write_bytes(b"x")
    with pytest.raises(SystemExit):
        predict(rd)


def test_seal_secondary_commits_new_findings_only(repo):
    from bw.predict import seal_secondary
    root, rd = repo
    p = predict(rd)
    assert seal_secondary(rd) is None  # nothing new since the seal
    (rd / "findings.whole_video.json").write_text(json.dumps({"findings": []}))
    s = seal_secondary(rd)
    log = lambda *a: subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True).stdout.strip()
    assert log("log", "-1", "--format=%s", s) == "predict: D01 secondary" and log("rev-parse", f"{s}~1") == p["sealed_commit"]
    assert log("show", "--name-only", "--format=", s) == "runs/D01/findings.whole_video.json"
