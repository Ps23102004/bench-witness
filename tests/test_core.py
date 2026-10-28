import pytest

from bw.cache import cache_key, cached
from bw.pricing import cost_usd, runs_affordable, sam_video_cost_usd
from bw.spend import SpendCapExceeded, SpendLog


def test_cost_math():
    assert abs(cost_usd("muse-wonder-1.0", 100_000, 0, 5_000) - 0.50) < 1e-9
    assert abs(cost_usd("muse-wonder-1.0", 100_000, 100_000, 0) - 0.02) < 1e-9
    assert runs_affordable(0.50) == 90
    assert runs_affordable(5.0) == 9
    assert runs_affordable(0) == 0
    assert abs(sam_video_cost_usd(10) - 0.01) < 1e-9  # 50-frame minimum
    assert abs(sam_video_cost_usd(3000) - 0.60) < 1e-9


def test_spend_cap(tmp_path):
    log = SpendLog(tmp_path / "spend.jsonl", cap_usd=1.0)
    log.record("muse-wonder-1.0", {"input_tokens": 1}, 0.75, "a")
    assert log.check(0.2) == pytest.approx(0.75)
    with pytest.raises(SpendCapExceeded):
        log.check(0.30)


def test_cache_hits_once(tmp_path):
    calls = []
    key = cache_key(model="m", prompt="p", file="abc")
    assert cached(key, lambda: calls.append(1) or "out", tmp_path) == "out"
    assert cached(key, lambda: calls.append(1) or "other", tmp_path) == "out"
    assert len(calls) == 1
