import json

from bw.cost import CACHE_HINTS, car_summary, cost_line, write_cost
from bw.pricing import cost_usd


def log(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def judge_rec(note, i, c, o, usd):
    return {"ts": "t", "model": "muse-wonder-1.0", "usage": {"input_tokens": i, "input_tokens_details": {"cached_tokens": c}, "output_tokens": o}, "cost_usd": usd, "note": note}


def test_cache_hints_are_the_verified_pair():
    assert CACHE_HINTS == {"prompt_cache_key": "bw-walkaround-judge", "prompt_cache_retention": "24h"}


def test_summary_counts_only_this_car_and_prices_the_uncached_counterfactual(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    run = tmp_path / "runs" / "c01"; run.mkdir(parents=True)
    other = tmp_path / "runs" / "c10"; other.mkdir(parents=True)
    spend = tmp_path / "spend.jsonl"
    cost_cached = cost_usd("muse-wonder-1.0", 10_000, 8_000, 500)
    log(spend, [
        judge_rec(f"judge sam_crops {run}/video.masked.mp4", 10_000, 8_000, 500, cost_cached),       # absolute path
        judge_rec("judge sam_crops runs/c01/video.masked.mp4", 10_000, 0, 500, cost_usd("muse-wonder-1.0", 10_000, 0, 500)),  # relative path
        {"ts": "t", "model": "sam-3.1", "usage": {"video_frames_processed": 1500}, "cost_usd": 0.3, "note": "runs/c01/sam-input.video.masked.mp4 door"},
        {"ts": "t", "model": "muse-voice-transcribe-1.0", "usage": {"audio_seconds": 90}, "cost_usd": 0.0045, "note": f"voice {run}/audio.wav"},
        judge_rec("judge sam_crops runs/c10/video.masked.mp4", 99_999, 0, 999, 9.0),                  # another car: ignored
    ])
    s = car_summary("runs/c01", spend)
    assert s["calls"] == 4 and s["sam_frames"] == 1500 and s["audio_seconds"] == 90.0
    assert s["input_tokens"] == 20_000 and s["cached_tokens"] == 8_000 and abs(s["cache_share"] - 0.4) < 1e-9
    assert abs(s["total_usd"] - (cost_cached + cost_usd("muse-wonder-1.0", 10_000, 0, 500) + 0.3 + 0.0045)) < 1e-3
    assert s["uncached_usd"] > s["total_usd"] and s["saved_usd"] > 0
    line = cost_line(s)
    assert "per walkaround (4 API calls)" in line and "40% of judge input tokens" in line


def test_empty_log_is_zero_not_a_crash(tmp_path):
    s = car_summary(tmp_path / "runs" / "c01", tmp_path / "nope.jsonl")
    assert s["calls"] == 0 and s["total_usd"] == 0 and s["cache_share"] == 0.0


def test_write_cost_saves_json_in_the_run_dir(tmp_path):
    run = tmp_path / "c01"; run.mkdir()
    log(tmp_path / "s.jsonl", [judge_rec(f"judge whole_video {run}/video.masked.mp4", 1000, 0, 10, 0.01)])
    s = write_cost(run, tmp_path / "s.jsonl")
    assert json.loads((run / "cost.json").read_text())["total_usd"] == s["total_usd"] == 0.01
