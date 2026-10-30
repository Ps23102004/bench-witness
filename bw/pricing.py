"""Meta Model API prices, from dev.meta.ai/docs/pricing-rate-limits (read 2026-10-27)."""

# USD per 1M tokens.
PRICES = {
    "muse-wonder-1.0": {"input": 4.00, "cached": 0.20, "output": 20.00},
    "muse-spark-1.3": {"input": 1.25, "cached": 0.15, "output": 4.25},
    "muse-spark-1.2": {"input": 1.25, "cached": 0.15, "output": 4.25},
}
SAM_USD_PER_1K_FRAMES = 0.20
SAM_MIN_FRAMES_PER_VIDEO = 50
SAM_USD_PER_1K_IMAGES = 2.50
VOICE_USD_PER_HOUR = 0.18
WONDER_VIDEO_USD_PER_2MIN = 0.16  # whole_video arm
WONDER_IMAGE_REQUEST_USD = 0.05  # conservative cost of one 12-image frame-arm request

# Roast-room cash rule for the $150 credits.
PROBE_CAP_USD = 15.0
ABLATION_CAP_USD = 90.0


def cost_usd(model, input_tokens, cached_tokens, output_tokens):
    p = PRICES[model]
    uncached = max(int(input_tokens) - int(cached_tokens or 0), 0)
    return (uncached * p["input"] + int(cached_tokens or 0) * p["cached"] + int(output_tokens) * p["output"]) / 1e6


def cost_from_usage(model, usage):
    """usage: openai Usage object or dict with input_tokens/output_tokens/input_tokens_details.cached_tokens."""
    if not isinstance(usage, dict):
        usage = usage.model_dump()
    cached = (usage.get("input_tokens_details") or {}).get("cached_tokens") or 0
    return cost_usd(model, usage.get("input_tokens", 0), cached, usage.get("output_tokens", 0))


def sam_video_cost_usd(frames):
    return max(int(frames), SAM_MIN_FRAMES_PER_VIDEO) * SAM_USD_PER_1K_FRAMES / 1000


def runs_affordable(cost_per_call, arms=2, cap=ABLATION_CAP_USD):
    """How many filmed runs fit the cap when each run is judged once per ablation arm."""
    return int(cap // (cost_per_call * arms)) if cost_per_call > 0 else 0
