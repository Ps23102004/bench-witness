"""Measured cost per car: prompt-cache hints for the judge calls and a summary read from spend.jsonl.

Cache hints verified against api.meta.ai on 2026-10-30 (muse-spark-1.3, tiny text probes): with prompt_cache_key the
second identical request was served 4,323 of 4,424 input tokens from cache (98%); an input_image data URL prefix was
cached too (4,451 of 4,526). Without the key, identical repeats showed 0 cached tokens. Whether a Files-API video
(input_file) prefix is cached is NOT verified: report whatever cached_tokens the real runs return.
"""
import json
from pathlib import Path

from bw.pricing import cost_usd
from bw.spend import SPEND_PATH

CACHE_HINTS = {"prompt_cache_key": "bw-walkaround-judge", "prompt_cache_retention": "24h"}


def _tokens(note):
    return [t for t in note.split() if "/" in t or t.endswith(".mp4") or t.endswith(".wav")]


def _belongs(note, run_dir):
    """True if any path in the spend note sits directly inside run_dir (absolute or relative, resolved)."""
    run = Path(run_dir).resolve()
    for t in _tokens(note):
        p = Path(t)
        if (p.resolve().parent == run) or (not p.is_absolute() and p.parent.name == run.name):
            return True
    return False


def car_summary(run_dir, spend_path=SPEND_PATH, pack=None) -> dict:
    """Totals for one run from the spend log (any pack; the name is historical). Cached reruns record nothing, so this is
    the ORIGINAL run's cost. An unmeasured (demo) pack adds "demo": true and its name."""
    spent, counterfactual, in_tok, cached_tok, out_tok, frames, audio_s = 0.0, 0.0, 0, 0, 0, 0, 0.0
    by_model, calls = {}, 0
    p = Path(spend_path)
    for line in (p.read_text().splitlines() if p.exists() else []):
        if not line.strip():
            continue
        rec = json.loads(line)
        if not _belongs(rec.get("note", ""), run_dir):
            continue
        calls += 1
        spent += rec["cost_usd"]
        by_model[rec["model"]] = round(by_model.get(rec["model"], 0.0) + rec["cost_usd"], 6)
        u = rec.get("usage") or {}
        if "input_tokens" in u:
            i, c, o = u.get("input_tokens", 0), (u.get("input_tokens_details") or {}).get("cached_tokens") or 0, u.get("output_tokens", 0)
            in_tok, cached_tok, out_tok = in_tok + i, cached_tok + c, out_tok + o
            counterfactual += cost_usd(rec["model"], i, 0, o)  # same call with nothing served from cache
        else:
            counterfactual += rec["cost_usd"]
        frames += u.get("video_frames_processed", 0) or 0
        audio_s += u.get("audio_seconds", 0) or 0
    demo = {"demo": True, "pack": pack.name} if pack is not None and pack.demo else {}
    return {**demo, "run": str(Path(run_dir)), "calls": calls, "total_usd": round(spent, 4), "uncached_usd": round(counterfactual, 4),
            "saved_usd": round(counterfactual - spent, 4), "input_tokens": in_tok, "cached_tokens": cached_tok,
            "cache_share": round(cached_tok / in_tok, 4) if in_tok else 0.0, "output_tokens": out_tok,
            "sam_frames": frames, "audio_seconds": round(audio_s, 1), "by_model": by_model}


def cost_line(s) -> str:
    """One honest line for the slide and the report page."""
    line = (f"${s['total_usd']:.2f} per walkaround ({s['calls']} API calls); "
            f"{s['cache_share'] * 100:.0f}% of judge input tokens served from cache, "
            f"${s['uncached_usd']:.2f} without caching")
    return line + f" [demo: unmeasured pack '{s['pack']}']" if s.get("demo") else line


def write_cost(run_dir, spend_path=SPEND_PATH, pack=None) -> dict:
    s = car_summary(run_dir, spend_path, pack)
    (Path(run_dir) / "cost.json").write_text(json.dumps(s, indent=2))
    return s
