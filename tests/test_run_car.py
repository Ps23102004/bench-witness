import json
import subprocess
from types import SimpleNamespace as NS

import pytest

from bw import render, run_car
from bw import sam_events as se
from bw.car_panels import PANELS
from bw.spend import SpendCapExceeded, SpendLog

W, H = 1280, 720


def make_video(path):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(path)], check=True)


def wire(i):
    return "".join(f"<{f}f>1<|box;x1={100 + 10 * i};y1=100;x2={300 + 10 * i};y2=300;w={W};h={H};c=0.9|>\n" for f in range(20))


class FakeApi:
    """SAM (model sam-3.1) and Wonder (everything else) behind one openai-shaped client."""
    def __init__(self):
        self.calls = 0
        self.files = NS(create=lambda file, purpose: NS(id="f1"), delete=lambda i: None)
        self.responses = NS(create=self._create)

    def _create(self, **kw):
        self.calls += 1
        text = kw["input"][0]["content"][0]["text"]
        if kw["model"] == se.MODEL:
            body = "" if text in ("license plate", "vin plate", "person", "car") else wire(len(text))
            return [NS(type="response.output_text.delta", delta=body),
                    NS(type="response.completed", response=NS(usage=NS(video_frames_processed=20)))]
        panel = next((p for p in PANELS if f"ONLY the panel: {p}." in text), None)
        found = [{"panel": panel, "condition": "clean", "confidence": 0.9, "t_s": 1.0, "evidence": "smooth"}] if panel else []
        return NS(output_text=json.dumps({"findings": found}), usage={"input_tokens": 1000, "output_tokens": 100})


class FakeHttp:
    def __init__(self):
        self.posts = 0

    def post(self, url, headers, files):
        self.posts += 1
        turns = [{"turnId": 1, "transcript": "the hood has a dent", "startMs": 500, "endMs": 1500}]
        return NS(raise_for_status=lambda: None, json=lambda: {"turns": turns})


def truth():
    return "panels:\n" + "".join(f"  {p}: clean\n" for p in PANELS) + \
        "planted:\n  - {panel: hood, condition: dent}\nclaims:\n  - {panel: hood, t_s: 1.0, truth: false}\n"


def test_run_car_offline_end_to_end(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # cache/ and results/ are cwd-relative
    monkeypatch.setenv("MODEL_API_KEY", "test")
    run = tmp_path / "runs" / "c01"
    run.mkdir(parents=True)
    make_video(run / "video.mp4")
    (run / "truth.yaml").write_text(truth())
    spend_path = tmp_path / "spend.jsonl"
    api, http = FakeApi(), FakeHttp()
    run_car.run_car(run, client=api, http=http, spend_path=spend_path, runs=1)

    assert (run / "ledger.sam_crops.md").exists() and (tmp_path / "results" / "gate.json").exists()
    for arm in run_car.ARMS:
        assert (run / f"findings.{arm}.json").exists() and (run / f"ledger.{arm}.json").exists()
    lines = [json.loads(l) for l in spend_path.read_text().splitlines()]
    sam = [l for l in lines if l["model"] == se.MODEL]
    assert len(sam) == len(se.CAR_CONCEPTS) + len(run_car.CONCEPTS) and len([l for l in lines if "voice" in l["model"]]) == 1
    # only privacy detection sees the unmasked video; every panel-tracking SAM call is on the masked copy
    panel_calls = [l for l in sam if not l["note"].startswith("privacy ")]
    assert panel_calls and all("video.masked.mp4" in l["note"] for l in panel_calls)
    ledger = json.loads((run / "ledger.sam_crops.json").read_text())
    assert ledger[0]["status"] == "CONTRADICTED" and (run / "hero.mp4").exists()


def test_cap_refuses_before_any_call(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "c01"
    run.mkdir()
    make_video(run / "video.mp4")
    spend_path = tmp_path / "spend.jsonl"
    SpendLog(spend_path).record("muse-wonder-1.0", None, 39.99)
    api = FakeApi()
    with pytest.raises(SpendCapExceeded):
        run_car.run_car(run, client=api, http=FakeHttp(), spend_path=spend_path)
    assert api.calls == 0 and not (run / "video.masked.mp4").exists()


def test_gate_pass_lifts_cap_to_90(tmp_path):
    assert run_car.spend_cap(tmp_path / "results") == 40.0
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "gate.json").write_text(json.dumps({"pass": False}))
    assert run_car.spend_cap(tmp_path / "results") == 40.0
    (tmp_path / "results" / "gate.json").write_text(json.dumps({"pass": True}))
    assert run_car.spend_cap(tmp_path / "results") == 90.0


def test_render_ledger_clip(tmp_path):
    make_video(tmp_path / "v.mp4")
    (tmp_path / "panels.json").write_text(json.dumps({"fps": 10, "frame_size": [W, H], "panels": {
        "hood": [[f, f / 10, 100, 100, 300, 300, 0.9] for f in range(20)]}}))
    (tmp_path / "ledger.json").write_text(json.dumps([{"claim_idx": 0, "text": "no dents", "panel": "hood", "seller_says": "ok",
                                                       "car_shows": "dent", "status": "CONTRADICTED", "confidence": 0.9, "t_s": 1.0}]))
    out = render.render_ledger_clip(tmp_path / "v.mp4", tmp_path / "panels.json", tmp_path / "ledger.json", tmp_path / "o.mp4",
                                    panel="hood", t_s=1.0, seconds=1)
    assert out.exists() and 0.5 < render.probe(out)[3] <= 1.5


def test_rerun_is_free_and_keeps_mask(tmp_path, monkeypatch):
    import hashlib
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MODEL_API_KEY", "test")
    run = tmp_path / "runs" / "c01"
    run.mkdir(parents=True)
    make_video(run / "video.mp4")
    api, http, sp = FakeApi(), FakeHttp(), tmp_path / "spend.jsonl"
    run_car.run_car(run, client=api, http=http, spend_path=sp, runs=1)
    h, calls = hashlib.md5((run / "video.masked.mp4").read_bytes()).hexdigest(), api.calls
    run_car.run_car(run, client=api, http=http, spend_path=sp, runs=1)
    assert api.calls == calls and hashlib.md5((run / "video.masked.mp4").read_bytes()).hexdigest() == h


def test_one_car_gate_does_not_clobber_passing_gate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MODEL_API_KEY", "test")
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "gate.json").write_text(json.dumps({"pass": True}))
    run = tmp_path / "runs" / "c01"
    run.mkdir(parents=True)
    make_video(run / "video.mp4")
    (run / "truth.yaml").write_text(truth())
    run_car.run_car(run, client=FakeApi(), http=FakeHttp(), spend_path=tmp_path / "s.jsonl", runs=1)
    assert json.loads((tmp_path / "results" / "gate.json").read_text()) == {"pass": True} and (run / "gate.json").exists()


def test_runs_zero_rejected(tmp_path):
    with pytest.raises(ValueError):
        run_car.run_car(tmp_path, client=None, http=None, runs=0)
