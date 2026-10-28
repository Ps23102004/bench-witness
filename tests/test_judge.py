import json
from types import SimpleNamespace

import pytest

from bw import judge as judge_mod
from bw.judge import SCHEMA, build_prompt, events_timeline, judge
from bw.spend import SpendCapExceeded, SpendLog

VERDICT = {"steps": [{"step": 1, "status": "DONE", "t_s": 3.5, "confidence": 0.9}],
           "deviations": [{"code": "SKIP_MIX", "step": 8, "t_s": 72.0, "evidence": "tube 2 never inverted"}]}
EVENTS = [{"t_start_s": 1.0, "t_end_s": 2.5, "kind": "OVER", "object": "dropper", "target": "red tube", "confidence": 0.93},
          {"t_start_s": 0.2, "t_end_s": 0.2, "kind": "GLOVES_ON", "object": "hand", "confidence": 0.8}]
USAGE = {"input_tokens": 100_000, "output_tokens": 2_000, "input_tokens_details": {"cached_tokens": 0}}


class FakeClient:
    def __init__(self, text=None):
        self.text = text or json.dumps(VERDICT)
        self.requests, self.uploaded, self.deleted = [], [], []
        self.files = SimpleNamespace(create=self._create, delete=self.deleted.append)
        self.responses = SimpleNamespace(create=self._respond)

    def _create(self, file, purpose):
        self.uploaded.append(purpose)
        return SimpleNamespace(id="file-1")

    def _respond(self, **kw):
        self.requests.append(kw)
        return SimpleNamespace(output_text=self.text, usage=USAGE)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # cache/ is relative to cwd
    video = tmp_path / "video.mp4"
    video.write_bytes(b"fake video bytes")
    return video, SpendLog(tmp_path / "spend.jsonl", cap_usd=90.0)


def _walk(node):
    yield node
    for v in node.values() if isinstance(node, dict) else node if isinstance(node, list) else []:
        yield from _walk(v)


def test_schema_valid_and_non_recursive():
    json.dumps(SCHEMA)
    assert "$ref" not in json.dumps(SCHEMA)
    assert SCHEMA["properties"]["deviations"]["items"]["properties"]["code"]["enum"] == [
        "SKIP_MIX", "TIP_REUSE", "WRONG_SOURCE", "ORDER_SWAP", "SKIP_TUBE", "NO_GLOVES"]
    try:
        import jsonschema
    except ImportError:
        return
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    jsonschema.validate(VERDICT, SCHEMA)


def test_prompts():
    base = build_prompt("PROTO", "video_only")
    assert "PROTO" in base and "dropper" not in base and "tracker" not in base.lower()
    ev = build_prompt("PROTO", "events", EVENTS)
    assert "1.0-2.5 OVER dropper->red tube 0.93" in ev
    assert "0.2-0.2 GLOVES_ON hand 0.80" in ev
    assert "not ground truth" in ev
    assert events_timeline(EVENTS).count("\n") == 1


def test_judge_saves_verdict_and_request_shape(env, tmp_path):
    video, spend = env
    fc = FakeClient()
    v = judge(fc, video, "PROTO", arm="events", events=EVENTS, spend=spend, run_dir=tmp_path)
    assert v == VERDICT
    assert json.loads((tmp_path / "verdict.events.json").read_text()) == VERDICT
    req = fc.requests[0]
    assert req["text"]["format"]["type"] == "json_schema" and req["text"]["format"]["name"] == "Verdict"
    assert req["max_output_tokens"] >= 8000 and req["reasoning"] == {"effort": "medium"}
    parts = req["input"][0]["content"]
    assert parts[1] == {"type": "input_file", "file_id": "file-1"}
    assert "OVER dropper->red tube" in parts[0]["text"]
    assert fc.uploaded == ["user_data"] and fc.deleted == ["file-1"]
    assert spend.total() == pytest.approx(0.4 + 0.04)


def test_keep_file(env):
    video, spend = env
    fc = FakeClient()
    judge(fc, video, "PROTO", spend=spend, keep_file=True)
    assert fc.deleted == []
    assert "tracker" not in fc.requests[0]["input"][0]["content"][0]["text"].lower()


def test_second_call_from_cache(env):
    video, spend = env
    fc = FakeClient()
    judge(fc, video, "PROTO", spend=spend)
    n = len(fc.requests)
    v = judge(FakeClient(text="not json"), video, "PROTO", spend=spend)
    assert v == VERDICT and len(fc.requests) == n
    judge(fc, video, "PROTO", spend=spend, effort="low")  # different key, new call
    assert len(fc.requests) == n + 1


def test_spend_cap_raises_before_request(env):
    video, _ = env
    spend = SpendLog(video.parent / "spend2.jsonl", cap_usd=2.0)  # default estimate 3.0 > cap
    fc = FakeClient()
    with pytest.raises(SpendCapExceeded):
        judge(fc, video, "PROTO", spend=spend)
    assert fc.requests == [] and fc.uploaded == []


def test_invalid_json_not_cached(env):
    video, spend = env
    with pytest.raises(json.JSONDecodeError):
        judge(FakeClient(text='{"steps": ['), video, "PROTO", spend=spend)
    assert judge(FakeClient(), video, "PROTO", spend=spend) == VERDICT


def test_spend_note_has_run_dir_for_ablation(env, tmp_path):
    from bw.ablation import _spend_by_arm
    _, spend = env
    run = tmp_path / "r01"
    run.mkdir()
    video = run / "video.mp4"
    video.write_bytes(b"x")
    judge(FakeClient(), video, "PROTO", spend=spend)
    assert _spend_by_arm(spend.path, ["video_only", "events"], ["r01"])["video_only"] > 0
    assert _spend_by_arm(spend.path, ["video_only", "events"], ["r02"])["video_only"] == 0


def test_unpriced_model_raises_before_request(env):
    video, spend = env
    fc = FakeClient()
    with pytest.raises(ValueError):
        judge(fc, video, "PROTO", spend=spend, model="muse-spark-typo")
    assert fc.requests == [] and fc.uploaded == []


def test_events_arm_needs_events(env):
    video, spend = env
    fc = FakeClient()
    with pytest.raises(ValueError):
        judge(fc, video, "PROTO", arm="events", spend=spend)
    assert fc.requests == []


def test_schema_change_misses_cache(env, monkeypatch):
    video, spend = env
    fc = FakeClient()
    judge(fc, video, "PROTO", spend=spend)
    monkeypatch.setattr(judge_mod, "SCHEMA", {**SCHEMA, "title": "v2"})
    judge(fc, video, "PROTO", spend=spend)
    assert len(fc.requests) == 2


def test_delete_failure_still_records_spend(env):
    video, spend = env
    fc = FakeClient()
    fc.files.delete = lambda _id: (_ for _ in ()).throw(RuntimeError("boom"))
    assert judge(fc, video, "PROTO", spend=spend) == VERDICT
    assert spend.total() > 0
