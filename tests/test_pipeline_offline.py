"""Offline end-to-end: SAM wire text -> sam/*.txt + events.json -> judge (fake) -> verdict.*.json -> scoreboard + gate 1."""
import json
from pathlib import Path
from types import SimpleNamespace as NS

import yaml

import bw.config
import bw.sam_events as se
from bw.ablation import load_labels, run_ablation
from bw.judge import judge
from bw.render import load_boxes
from bw.spend import SpendLog

ROOT = Path(__file__).resolve().parent.parent
FPS, W, H = 10, 1920, 1080


def wire(frames, x1, y1, x2, y2):
    return "".join(f"<{f}f>1<|box;x1={x1(f)};y1={y1(f)};x2={x2(f)};y2={y2(f)};w={W};h={H};c=0.9|>\n" for f in frames)


R01_SAM = {  # gloves 0-0.5s, dropper tip over red tube 1.0-1.9s, red tube lifted 2.5-3.2s
    "gloved hand": wire(range(6), lambda f: 100, lambda f: 100, lambda f: 200, lambda f: 200),
    "dropper": wire(range(10, 20), lambda f: 490, lambda f: 440, lambda f: 510, lambda f: 500),
    "red tube": wire(range(40), lambda f: 480, lambda f: 180 if 25 <= f < 33 else 480,
                     lambda f: 520, lambda f: 220 if 25 <= f < 33 else 520),
}


class FakeSam:
    def __init__(self, wires):
        self.wires, self.deleted = wires, []
        self.files = NS(create=lambda file, purpose: NS(id="file-sam"), delete=self.deleted.append)
        self.responses = NS(create=self._stream)

    def _stream(self, **kw):
        text = self.wires.get(kw["input"][0]["content"][0]["text"], "")  # zero matches = empty output
        return [*(NS(type="response.output_text.delta", delta=line) for line in text.splitlines(keepends=True)),
                NS(type="response.completed", response=NS(usage=NS(video_frames_processed=40)))]


class FakeJudge:
    """events arm sees the tracker log and flags SKIP_MIX@8 on r01 only; video_only flags nothing."""
    def __init__(self):
        self.files = NS(create=lambda file, purpose: NS(id="file-j"), delete=lambda _id: None)
        self.responses = NS(create=self._respond)

    def _respond(self, **kw):
        text = kw["input"][0]["content"][0]["text"]
        devs = [{"code": "SKIP_MIX", "step": 8, "t_s": 3.0, "evidence": "x"}] if "OVER dropper->red tube" in text else []
        out = {"steps": [{"step": 1, "status": "DONE", "t_s": 0.0, "confidence": 0.9}], "deviations": devs}
        return NS(output_text=json.dumps(out), usage={"input_tokens": 30_000, "output_tokens": 1_000})


def make_run(root, name, deviations, wires, monkeypatch, spend_path):
    rd = root / "runs" / name
    rd.mkdir(parents=True)
    (rd / "video.mp4").write_bytes(f"fake {name}".encode())  # distinct bytes: cache keys hash the file
    labels = yaml.safe_load((ROOT / "runs" / "labels.template.yaml").read_text())
    (rd / "labels.yaml").write_text(yaml.safe_dump({**labels, "run": name, "deviations": deviations}))
    sam = FakeSam(wires)
    monkeypatch.setattr(bw.config, "client", lambda: sam)
    monkeypatch.setattr(se, "probe", lambda v: (FPS, (640, 360), 40))
    monkeypatch.setattr(se, "sam_input", lambda v: v)  # no ffmpeg on a fake video
    se.main([str(rd / "video.mp4"), "--spend-log", str(spend_path), "--concepts", *R01_SAM])
    assert sam.deleted == ["file-sam"]
    return rd


def test_pipeline_offline(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # cache/ is cwd-relative
    spend_path = tmp_path / "spend.jsonl"
    r01 = make_run(tmp_path, "r01", [{"code": "SKIP_MIX", "step": 8, "t_start_s": 2.0, "note": "x"}], R01_SAM, monkeypatch, spend_path)
    r02 = make_run(tmp_path, "r02", [], {}, monkeypatch, spend_path)

    ev = json.loads((r01 / "events.json").read_text())
    assert ev["fps"] == FPS and ev["frame_size"] == [W, H]  # wire w/h beats the probed size
    assert [(e["kind"], e["object"], e["target"]) for e in ev["events"]] == [
        ("GLOVES_ON", "gloved hand", None), ("OVER", "dropper", "red tube"), ("LIFTED", "red tube", None)]
    assert json.loads((r02 / "events.json").read_text())["events"] == []
    assert set(load_boxes(r01 / "sam")) == set(R01_SAM) and len(load_boxes(r01 / "sam")["red tube"]) == 40
    assert load_labels(r01)["deviations"][0]["code"] == "SKIP_MIX"

    spend = SpendLog(spend_path)
    for rd in (r01, r02):
        events = json.loads((rd / "events.json").read_text())["events"]  # same unwrap as judge.main
        for arm in ("video_only", "events"):
            judge(FakeJudge(), rd / "video.mp4", "PROTO", arm=arm, events=events if arm == "events" else None,
                  spend=spend, run_dir=rd)
        assert (rd / "verdict.events.json").exists() and (rd / "verdict.video_only.json").exists()

    res = run_ablation([r01, r02], out_dir=tmp_path / "results", spend_path=spend_path)
    g = res["gate_1"]
    assert g["runs"] == ["r01", "r02"] and g["pass"] and g["events_only_catches"] == ["r01:SKIP_MIX@8"]
    assert res["totals"]["events"]["mean_t_err"] == 1.0
    sam_cost = 6 * 0.01  # 3 concepts x 2 runs at the 50-frame minimum
    assert res["totals"]["events"]["cost_usd"] == round(res["totals"]["video_only"]["cost_usd"] + sam_cost, 4)
    assert "Gate 1 over r01,r02: PASS" in (tmp_path / "results" / "scoreboard.md").read_text()
