"""Append-only spend log with a hard cap. One JSON line per API call."""
import json
import threading
import time
from pathlib import Path

from bw.pricing import ABLATION_CAP_USD

SPEND_PATH = Path(__file__).resolve().parent.parent / "spend.jsonl"  # repo root: one cap for every CLI, any cwd


class SpendCapExceeded(RuntimeError):
    pass


class SpendLog:
    _lock = threading.Lock()  # one per process: instances on the same file must not interleave either

    def __init__(self, path=SPEND_PATH, cap_usd=ABLATION_CAP_USD):
        self.path = Path(path)
        self.cap_usd = cap_usd

    def total(self):
        with self._lock:
            if not self.path.exists():
                return 0.0
            return sum(json.loads(line)["cost_usd"] for line in self.path.read_text().splitlines() if line.strip())

    def check(self, next_cost_estimate=0.0):
        """Raise before a call that would cross the cap. Call this BEFORE the API request.

        ponytail: concurrent callers can all pass before any records, so the cap can be overshot by about
        max_workers requests; reserve the estimate here if that ever matters.
        """
        spent = self.total()
        if spent + next_cost_estimate > self.cap_usd:
            raise SpendCapExceeded(f"spent ${spent:.2f} + est ${next_cost_estimate:.2f} would exceed cap ${self.cap_usd:.2f}")
        return spent

    def record(self, model, usage, cost_usd, note=""):
        if usage is not None and not isinstance(usage, dict):
            usage = usage.model_dump()
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": model, "usage": usage, "cost_usd": round(float(cost_usd), 6), "note": note}
        with self._lock, self.path.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        return rec
