import json
import subprocess
import threading
import time
from types import SimpleNamespace as NS

import pytest

from bw import sam_events as se
from bw.car_panels import track_panels
from bw.privacy import CONCEPTS, mask_video
from bw.spend import SpendLog

DELAY = 0.25


class SleepySam:
    """openai-shaped SAM client: every request sleeps, so serial runs take n * DELAY."""
    def __init__(self, fail=(), delays=None):
        self.fail, self.delays, self.lock = set(fail), delays or {}, threading.Lock()
        self.calls, self.uploads, self.deleted, self.active, self.peak = [], 0, [], 0, 0
        self.files = NS(create=self._upload, delete=self.deleted.append)
        self.responses = NS(create=self._create)

    def _upload(self, file, purpose):
        with self.lock:
            self.uploads += 1
        time.sleep(0.05)  # a second uploader would be caught racing here
        return NS(id="file-sam")

    def _create(self, **kw):
        concept = kw["input"][0]["content"][0]["text"]
        with self.lock:
            self.calls.append(concept)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            time.sleep(self.delays.get(concept, DELAY))
            if concept in self.fail:
                raise RuntimeError(f"boom {concept}")
            return [NS(type="response.output_text.delta", delta=""),
                    NS(type="response.completed", response=NS(usage=NS(video_frames_processed=40)))]
        finally:
            with self.lock:
                self.active -= 1


@pytest.fixture
def panels_env(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(se, "probe", lambda v: (10.0, (1280, 720), 40))
    monkeypatch.setattr(se, "sam_input", lambda v: v)
    v = tmp_path / "video.mp4"
    v.write_bytes(b"fake video")
    return tmp_path, v


def test_track_panels_runs_concepts_concurrently(panels_env):
    tmp, v = panels_env
    fake = SleepySam()
    t0 = time.perf_counter()
    track_panels(fake, v, spend=SpendLog(tmp / "s.jsonl"))
    elapsed = time.perf_counter() - t0
    n = len(se.CAR_CONCEPTS)
    assert sorted(fake.calls) == sorted(se.CAR_CONCEPTS) and fake.peak > 1
    assert elapsed < n * DELAY / 2  # serial would be n * DELAY
    assert fake.uploads == 1 and fake.deleted == ["file-sam"]  # one shared file_id, deleted once
    lines = [json.loads(l) for l in (tmp / "s.jsonl").read_text().splitlines()]
    assert len(lines) == n and all(l["model"] == se.MODEL for l in lines)


def test_max_workers_one_is_serial(panels_env):
    tmp, v = panels_env
    fake = SleepySam()
    track_panels(fake, v, spend=SpendLog(tmp / "s.jsonl"), max_workers=1)
    assert fake.peak == 1 and fake.calls == list(se.CAR_CONCEPTS)


def test_max_workers_bounds_concurrency(panels_env):
    tmp, v = panels_env
    fake = SleepySam()
    track_panels(fake, v, spend=SpendLog(tmp / "s.jsonl"), max_workers=3)
    assert fake.peak == 3


def test_result_order_is_deterministic_whatever_finishes_first(panels_env):
    tmp, v = panels_env
    # the first concepts are the slowest, so they finish last
    delays = {c: DELAY * (len(se.CAR_CONCEPTS) - i) / 3 for i, c in enumerate(se.CAR_CONCEPTS)}
    a = track_panels(SleepySam(delays=delays), v, spend=SpendLog(tmp / "s.jsonl"))
    assert list(a) == [n for names in se.CAR_CONCEPTS.values() for n in names]


def test_error_lets_others_finish_raises_first_and_caches_nothing_for_it(panels_env):
    tmp, v = panels_env
    fake = SleepySam(fail=("hood", "roof"), delays={"hood": 0.4, "roof": 0.05})  # roof fails first in time, hood first in order
    with pytest.raises(RuntimeError, match="boom hood"):
        track_panels(fake, v, spend=SpendLog(tmp / "s.jsonl"))
    assert sorted(fake.calls) == sorted(se.CAR_CONCEPTS)  # nobody was cancelled
    assert fake.deleted == ["file-sam"]
    assert len(list((tmp / "cache").glob("*.txt"))) == len(se.CAR_CONCEPTS) - 2  # failed streams are not cached
    assert not (tmp / "sam" / "hood.txt").exists()
    # a failed request still sent: it is billed and recorded
    assert len((tmp / "s.jsonl").read_text().splitlines()) == len(se.CAR_CONCEPTS)


def test_cache_hit_run_uploads_nothing(panels_env):
    tmp, v = panels_env
    track_panels(SleepySam(), v, spend=SpendLog(tmp / "s.jsonl"))
    again = SleepySam()
    track_panels(again, v, spend=SpendLog(tmp / "s.jsonl"))
    assert again.calls == [] and again.uploads == 0 and again.deleted == []


def test_mask_video_runs_concepts_concurrently(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = tmp_path / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=orange:s=128x96:r=30:d=1",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    fake = SleepySam()
    t0 = time.perf_counter()
    out = mask_video(fake, v, tmp_path / "video.masked.mp4", spend=SpendLog(tmp_path / "s.jsonl"))
    elapsed = time.perf_counter() - t0
    assert out.exists() and sorted(fake.calls) == sorted(CONCEPTS)
    assert fake.uploads == 1 and fake.deleted == ["file-sam"] and fake.peak > 1
    assert elapsed < len(CONCEPTS) * DELAY * 0.75 + 1.5  # serial would be 4 * DELAY plus ffmpeg; 4 concepts overlap


def test_mask_video_error_finishes_others_then_raises_first(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    v = tmp_path / "video.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=orange:s=128x96:r=30:d=1",
                    "-pix_fmt", "yuv420p", str(v)], check=True)
    fake = SleepySam(fail=("car", "person"), delays={"car": 0.05, "person": 0.3})
    with pytest.raises(RuntimeError, match="boom person"):  # CONCEPTS order: person before car
        mask_video(fake, v, tmp_path / "video.masked.mp4", spend=SpendLog(tmp_path / "s.jsonl"))
    assert sorted(fake.calls) == sorted(CONCEPTS) and fake.deleted == ["file-sam"]
    assert not (tmp_path / "video.masked.mp4").exists()


def test_spend_log_is_thread_safe(tmp_path):
    log = SpendLog(tmp_path / "s.jsonl", cap_usd=1e9)
    pad = "x" * 5000  # long lines make an unlocked append interleave

    def work():
        for _ in range(100):
            log.record("m", {"pad": pad}, 0.01, "n")
            log.check(0.0)

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    lines = (tmp_path / "s.jsonl").read_text().splitlines()
    assert len(lines) == 800 and all(json.loads(l)["usage"]["pad"] == pad for l in lines)
    assert log.total() == pytest.approx(8.0)
