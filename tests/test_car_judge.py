import json
import logging
import re
from types import SimpleNamespace

import pytest
from PIL import Image

from bw import car_judge as cj
from bw.car_judge import CAR_SCHEMA, judge_car, parse_findings
from bw.spend import SpendLog

USAGE = {"input_tokens": 1000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 0}}
DOOR = "rear-left door"
PANELS_FIXTURE = {"fps": 10, "frame_size": [64, 48], "panels": {
    DOOR: [[f, f / 10, 10, 10, 30, 30, 0.9] for f in range(0, 120)],
    "hood": [[f, f / 10, 5, 5, 20, 20, 0.9] for f in range(0, 120, 2)]}}
CLAIM_RL_DOOR_OK = {"idx": 0, "text": "rear left door is original", "panel": DOOR, "polarity": "ok",
                    "t_start_s": 4.0, "t_end_s": 5.5, "status": "mapped"}


class FakeWonder:
    def __init__(self):
        self.images_per_request, self.frames_requested, self.requests = [], {}, []
        self.files = SimpleNamespace(create=lambda file, purpose: SimpleNamespace(id="f1"), delete=lambda i: None)
        self.responses = SimpleNamespace(create=self._respond)

    def _respond(self, **kw):
        self.requests.append(kw)
        content = kw["input"][0]["content"]
        text = content[0]["text"]
        m = re.search(r"ONLY the panel: (.+?)\.", text)
        if m:
            self.images_per_request.append(sum(c["type"] == "input_image" for c in content))
            self.frames_requested[m[1]] = [int(re.match(r"frame (\d+)", c["text"])[1]) for c in content[1:] if c.get("text", "").startswith("frame ")]
            out = {"findings": [{"panel": m[1], "condition": "clean", "confidence": 0.9, "t_s": 1.0, "evidence": "ok"}]}
        else:
            out = {"findings": [{"panel": "hood", "condition": "dent", "confidence": 0.8, "t_s": 2.0, "evidence": "dent"}]}
        return SimpleNamespace(output_text=json.dumps(out), usage=USAGE)


@pytest.fixture(autouse=True)
def fake_media(monkeypatch):
    def no_sam_input(v):
        raise AssertionError("judge must not route the masked video through sam_input")
    monkeypatch.setattr(cj.se, "sam_input", no_sam_input)
    monkeypatch.setattr(cj.se, "probe", lambda v: (10.0, (64, 48), 120))
    monkeypatch.setattr(cj, "grab_frame", lambda v, t: Image.new("RGB", (64, 48), "gray"))


def make_video(tmp_path):
    v = tmp_path / "video.masked.mp4"
    v.write_bytes(b"fake")
    return v


def test_unknown_panel_dropped(caplog):
    with caplog.at_level(logging.WARNING):
        out = parse_findings('{"findings":[{"panel":"spoiler","condition":"dent","confidence":0.9,"t_s":1,"evidence":"x"}]}')
    assert out == [] and "spoiler" in caplog.text


def test_schema_enums():
    p = CAR_SCHEMA["properties"]["findings"]["items"]["properties"]
    assert "hood" in p["panel"]["enum"] and "unverifiable" in p["condition"]["enum"]
    json.dumps(CAR_SCHEMA)


def test_sam_crops_sends_at_most_12_images_per_panel(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    out = judge_car(fake, make_video(tmp_path), arm="sam_crops", panels=PANELS_FIXTURE, spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    assert max(fake.images_per_request) == 12 and len(fake.images_per_request) == 2
    assert (tmp_path / "findings.sam_crops.json").exists() and len(out["findings"]) == 2
    # every request carries the verified prompt-cache hints (bw/cost.py), so repeats are served from cache
    assert fake.requests and all(r["prompt_cache_key"] == "bw-walkaround-judge" and r["prompt_cache_retention"] == "24h" for r in fake.requests)


def test_voice_frames_only_inside_window(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    judge_car(fake, make_video(tmp_path), arm="voice_frames", panels=PANELS_FIXTURE, claims=[CLAIM_RL_DOOR_OK],
              spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    assert list(fake.frames_requested) == [DOOR]
    assert all(20 <= f <= 75 for f in fake.frames_requested[DOOR]) and len(fake.frames_requested[DOOR]) == 12


def test_uniform_frames_ignore_claims(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    judge_car(fake, make_video(tmp_path), arm="uniform_frames", panels=PANELS_FIXTURE, spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    assert all(n == 12 for n in fake.images_per_request) and fake.frames_requested[DOOR][0] == 0 and fake.frames_requested[DOOR][-1] == 119


def test_whole_video_and_cache_and_run_key(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    kw = dict(arm="whole_video", spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    v = make_video(tmp_path)
    judge_car(fake, v, **kw); judge_car(fake, v, **kw)
    assert len(fake.requests) == 1  # second call cached
    judge_car(fake, v, run=2, **kw)
    assert len(fake.requests) == 2


def test_refuses_unmasked(tmp_path):
    with pytest.raises(ValueError, match="masked"):
        judge_car(FakeWonder(), tmp_path / "video.mp4", arm="whole_video")


def test_whole_video_upload_only_on_cache_miss(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    uploads = []
    fake.files = SimpleNamespace(create=lambda file, purpose: uploads.append(1) or SimpleNamespace(id="f1"), delete=lambda i: None)
    kw = dict(arm="whole_video", spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    v = make_video(tmp_path)
    judge_car(fake, v, **kw); judge_car(fake, v, **kw)
    assert len(uploads) == 1 and len(fake.requests) == 1


def test_moved_boxes_miss_cache(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    kw = dict(arm="sam_crops", spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    v = make_video(tmp_path)
    judge_car(fake, v, panels=PANELS_FIXTURE, **kw)
    n = len(fake.requests)
    moved = {**PANELS_FIXTURE, "panels": {p: [[r[0], r[1], 40, 30, 60, 45, r[6]] for r in rs] for p, rs in PANELS_FIXTURE["panels"].items()}}
    judge_car(fake, v, panels=moved, **kw)
    assert len(fake.requests) == 2 * n


def test_frame_arm_cached_rerun_grabs_no_frames(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    kw = dict(arm="sam_crops", panels=PANELS_FIXTURE, spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    v = make_video(tmp_path)
    judge_car(fake, v, **kw)
    grabs = []
    monkeypatch.setattr(cj, "grab_frame", lambda v, t: grabs.append(t))
    judge_car(fake, v, **kw)
    assert not grabs


def test_runs_write_per_run_files(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    v = make_video(tmp_path)
    for r in (1, 2, 3):
        judge_car(fake, v, arm="whole_video", run=r, spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    assert {f"findings.whole_video.run{r}.json" for r in (1, 2, 3)} <= {p.name for p in tmp_path.iterdir()}


def test_findings_filtered_to_requested_panel(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    orig = fake._respond
    def stray(**kw):
        r = orig(**kw)
        out = json.loads(r.output_text)
        if "ONLY the panel: roof." not in kw["input"][0]["content"][0]["text"]: out["findings"].append({"panel": "roof", "condition": "dent", "confidence": 1, "t_s": 1, "evidence": "x"})
        return SimpleNamespace(output_text=json.dumps(out), usage=USAGE)
    fake.responses = SimpleNamespace(create=stray)
    out = judge_car(fake, make_video(tmp_path), arm="uniform_frames", panels=PANELS_FIXTURE, spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path)
    assert not [f for f in out["findings"] if f["condition"] == "dent" and f["panel"] == "roof" and f["confidence"] == 1]


# --- contact_crops / shuffled_frames: one request for every zone (doffing pack) ---
def _doff():
    from bw.packs import load_pack
    return load_pack("doffing")


class ZoneWonder(FakeWonder):
    """Answers a subset of zones; records the per-request labels."""
    def __init__(self, answer=("left palm",)):
        super().__init__()
        self.answer, self.labels = answer, []

    def _respond(self, **kw):
        self.requests.append(kw)
        c = kw["input"][0]["content"]
        assert "Report one finding for EVERY zone" in c[0]["text"]
        self.labels.append([x["text"] for x in c[1:] if x["type"] == "input_text"])
        out = {"findings": [{"panel": z, "condition": "contaminated", "confidence": 0.8, "t_s": 1.0, "evidence": "x"} for z in self.answer]}
        return SimpleNamespace(output_text=json.dumps(out), usage=USAGE)


def _contact(tmp_path, frames):
    (tmp_path / "contact.json").write_text(json.dumps({"fps": 10, "frame_size": [64, 48], "windows": [],
                                                       "rows": [[f, f / 10, 10, 10, 30, 30] for f in frames]}))


def test_contact_crops_one_request_missing_zones_filled(tmp_path, monkeypatch):
    fake = ZoneWonder(); monkeypatch.chdir(tmp_path); _contact(tmp_path, range(20, 60))
    out = judge_car(fake, make_video(tmp_path), arm="contact_crops", spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path, pack=_doff())
    assert len(fake.requests) == 1 and len(fake.labels[0]) == 12 and fake.labels[0][0] == "frame 20 t=2.00s"
    by = {f["panel"]: f for f in out["findings"]}
    assert set(by) == set(_doff().areas) and by["left palm"]["condition"] == "contaminated"
    assert by["right wrist"] == {"panel": "right wrist", "condition": "unverifiable", "confidence": 0, "t_s": None, "evidence": "no finding returned"}
    assert (tmp_path / "findings.contact_crops.json").exists()


def test_contact_crops_no_windows_fails_closed_without_call(tmp_path, monkeypatch):
    fake = ZoneWonder(); monkeypatch.chdir(tmp_path)
    for setup in (lambda: None, lambda: _contact(tmp_path, [])):  # missing file, then empty rows
        setup()
        out = judge_car(fake, make_video(tmp_path), arm="contact_crops", spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path, pack=_doff())
        assert [f["panel"] for f in out["findings"]] == _doff().areas and {f["condition"] for f in out["findings"]} == {"unverifiable"}
    assert fake.requests == []


def test_contact_crops_boxes_change_cache_key(tmp_path, monkeypatch):
    fake = ZoneWonder(); monkeypatch.chdir(tmp_path); _contact(tmp_path, range(20, 30))
    kw = dict(arm="contact_crops", spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path, pack=_doff())
    v = make_video(tmp_path)
    judge_car(fake, v, **kw); judge_car(fake, v, **kw)
    assert len(fake.requests) == 1
    (tmp_path / "contact.json").write_text(json.dumps({"fps": 10, "frame_size": [64, 48], "windows": [],
                                                       "rows": [[f, f / 10, 20, 20, 40, 40] for f in range(20, 30)]}))
    judge_car(fake, v, **kw)
    assert len(fake.requests) == 2


def test_shuffled_frames_deterministic_one_request_no_times(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = make_video(tmp_path)
    orders = []
    for n in (1, 2):
        fake = ZoneWonder(); frames = []
        monkeypatch.setattr(cj, "grab_frame", lambda vv, t, fr=frames: fr.append(round(t * 10)) or Image.new("RGB", (64, 48)))
        out = judge_car(fake, v, arm="shuffled_frames", panels=PANELS_FIXTURE, run=n, spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path, pack=_doff())
        assert len(fake.requests) == 1 and fake.labels[0] == [f"image {k}" for k in range(1, 13)] and len(out["findings"]) == 8
        orders.append(frames)
    assert orders[0] == orders[1] and orders[0] != sorted(orders[0]) and sorted(orders[0])[0] == 0 and sorted(orders[0])[-1] == 119


def test_zones_request_keeps_conflicting_findings(tmp_path, monkeypatch):
    fake = ZoneWonder(answer=("left wrist", "left wrist")); monkeypatch.chdir(tmp_path); _contact(tmp_path, range(20, 30))
    orig = fake._respond
    def two(**kw):  # clean then contaminated for one zone
        r = json.loads(orig(**kw).output_text); r["findings"][0]["condition"] = "clean"
        return SimpleNamespace(output_text=json.dumps(r), usage=USAGE)
    fake.responses = SimpleNamespace(create=two)
    out = judge_car(fake, make_video(tmp_path), arm="contact_crops", spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path, pack=_doff())
    lw = [f["condition"] for f in out["findings"] if f["panel"] == "left wrist"]
    assert lw == ["clean", "contaminated"] and len(out["findings"]) == 9
    from bw.zone_gate import predicted
    assert predicted(out["findings"])["left wrist"] == "unverifiable"


def test_glow_uniform_frames_one_request_with_times(tmp_path, monkeypatch):
    fake = ZoneWonder(); monkeypatch.chdir(tmp_path)
    out = judge_car(fake, make_video(tmp_path), arm="uniform_frames", panels=PANELS_FIXTURE, spend=SpendLog(tmp_path / "s.jsonl"), run_dir=tmp_path, pack=_doff())
    assert len(fake.requests) == 1 and fake.labels[0][0] == "frame 0 t=0.00s" and fake.labels[0][-1] == "frame 119 t=11.90s"
    assert {f["panel"] for f in out["findings"]} == set(_doff().areas)
