"""Offline end-to-end Glow Check: real ffmpeg video -> mask -> fake SAM glove/hand -> contact -> fake Wonder arms
-> prediction committed in a temp git repo -> card -> template verdict -> synthetic truth -> zone_gate scoreboard."""
import json
import subprocess
from types import SimpleNamespace as NS

import pytest

from bw.glow import run_glow
from bw.zone_gate import ZONES, scoreboard

W, H = 1280, 720  # sam_input scales to 1280 wide; the wire carries the displayed size
GLOVE = (100, 100, 300, 300)
BARE = (305, 100, 500, 300)  # 5 px from the glove: skin contact
HIT = "right wrist"


def box(oid, b):
    return f"{oid}<|box;x1={b[0]};y1={b[1]};x2={b[2]};y2={b[3]};w={W};h={H};c=0.9|>"


def wire(per_frame):
    return "".join(f"<{f}f>{''.join(box(i + 1, b) for i, b in enumerate(bs))}\n" for f, bs in per_frame.items())


class Fake:
    """SAM (stream=True) answers from wires keyed by concept text; Wonder answers every zone, HIT contaminated."""

    def __init__(self, wires):
        self.wires, self.wonder = wires, []
        self.files = NS(create=lambda file, purpose: NS(id="file-x"), delete=lambda _id: None)
        self.responses = NS(create=self._create)

    def _create(self, **kw):
        text = kw["input"][0]["content"][0]["text"]
        if kw.get("stream"):
            return iter([NS(type="response.output_text.delta", delta=self.wires.get(text, "")),
                         NS(type="response.completed", response=NS(usage=NS(video_frames_processed=20)))])
        self.wonder.append(kw)
        zones = [z for z in ZONES if f"Report ONLY the panel: {z}." in text] or ZONES
        out = {"findings": [{"panel": z, "condition": "contaminated" if z == HIT else "clean", "confidence": 0.9,
                             "t_s": 1.0 if z == HIT else None, "evidence": "x"} for z in zones]}
        return NS(output_text=json.dumps(out), usage={"input_tokens": 1000, "output_tokens": 100})


def git(*a, cwd):
    return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def run_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # cache/ is cwd-relative
    monkeypatch.setenv("BW_PROTOCOL", "glow")
    monkeypatch.setattr("bw.speak.shutil.which", lambda _: None)  # no say/afplay during tests
    repo = tmp_path / "repo"
    rd = repo / "runs" / "D01"
    rd.mkdir(parents=True)
    git("init", "-q", cwd=repo)
    git("config", "user.email", "t@t", cwd=repo)
    git("config", "user.name", "t", cwd=repo)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=repo)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=30:duration=2",
                    "-pix_fmt", "yuv420p", str(rd / "video.mp4")], check=True)
    return rd


def go(rd, tmp_path, hands, arms=("contact_crops", "shuffled_frames", "uniform_frames", "whole_video")):
    fake = Fake({"glove": wire({f: [GLOVE] for f in range(20)}), "hand": wire(hands)})
    p = run_glow(rd, client=fake, arms=arms, spend_path=tmp_path / "spend.jsonl", speak_client=None)
    return fake, p


def test_glow_end_to_end(run_dir, tmp_path):
    hands = {f: [GLOVE] + ([BARE] if 8 <= f <= 12 else []) for f in range(20)}  # gloved hand always, bare skin 8-12
    fake, p = go(run_dir, tmp_path, hands)

    c = json.loads((run_dir / "contact.json").read_text())
    assert [(w["start_f"], w["end_f"]) for w in c["windows"]] == [(3, 17)]  # 8-12 padded by 5
    assert c["frame_size"] == [W, H] and len(c["rows"]) == 15
    for arm in ("contact_crops", "shuffled_frames", "uniform_frames", "whole_video"):
        assert (run_dir / f"findings.{arm}.json").exists(), arm

    pred = json.loads((run_dir / "prediction.json").read_text())
    assert pred["zones"][HIT] == "contaminated" and all(pred["zones"][z] == "clean" for z in ZONES if z != HIT)
    repo = run_dir.parent.parent
    show = lambda c: set(git("show", "--name-only", "--format=", c, cwd=repo).splitlines())
    sec = {f"runs/D01/findings.{a}.json" for a in ("shuffled_frames", "uniform_frames", "whole_video")}
    assert {"runs/D01/prediction.json", "runs/D01/findings.contact_crops.json"} <= show(p["sealed_commit"])
    assert not sec & show(p["sealed_commit"])  # sealed before the secondary arms ran
    assert git("log", "-1", "--format=%s", cwd=repo) == "predict: D01 secondary" and sec <= show("HEAD")
    assert json.loads(git("show", "HEAD:runs/D01/prediction.json", cwd=repo))["zones"] == pred["zones"]
    assert (run_dir / "card.png").stat().st_size > 0
    assert "Likely contaminated: right wrist." in (run_dir / "verdict.txt").read_text()

    from test_zone_gate import photos
    photos(run_dir)  # UV photos after both seals
    (run_dir / "truth.json").write_text(json.dumps({"ordering_ok": True, "exposure_ok": True, "threshold": {"glow_mm2": 10.0},
                                                    "zones": {z: {"contaminated": z == HIT} for z in ZONES}}))
    sb = scoreboard([run_dir], expected=("D01",))
    assert sb["n_runs"] == 1 and sb["unverifiable_runs"] == {} and sb["tampered_arms"] == {}
    assert sb["arms"]["contact_crops"]["accuracy"] == 1.0 and sb["claims"]["A_zero_false_clean"]


def test_glow_no_contact_is_unverifiable(run_dir, tmp_path):
    fake, p = go(run_dir, tmp_path, {f: [GLOVE] for f in range(20)}, arms=("contact_crops",))  # gloved only, no skin
    assert json.loads((run_dir / "contact.json").read_text())["windows"] == []
    assert fake.wonder == []  # fail closed: no Wonder call for contact_crops
    assert set(p["zones"].values()) == {"unverifiable"}
    assert "Could not see" in (run_dir / "verdict.txt").read_text()


def test_secondary_failure_still_seals_and_says_take_photos(run_dir, tmp_path, monkeypatch, capsys):
    import bw.glow
    real = bw.glow.judge_car

    def flaky(*a, arm, **kw):
        if arm == "whole_video":
            raise RuntimeError("upload timed out")
        return real(*a, arm=arm, **kw)
    monkeypatch.setattr(bw.glow, "judge_car", flaky)
    go(run_dir, tmp_path, {f: [GLOVE] + ([BARE] if 8 <= f <= 12 else []) for f in range(20)})
    out = capsys.readouterr().out
    assert "prediction committed" in out and "secondary arm whole_video failed" in out
    assert out.strip().splitlines()[-1] == "NOW take the truth photos (back, palm)"
    assert not (run_dir / "findings.whole_video.json").exists()


def test_refuses_before_any_api_call_when_uv_photos_exist(run_dir, tmp_path):
    (run_dir / "uv_back.jpg").write_bytes(b"x")
    with pytest.raises(SystemExit, match="before the truth photos"):
        run_glow(run_dir, client=None, spend_path=tmp_path / "spend.jsonl", speak=False)  # client None: any API work would crash
