"""Muse Wonder picks the physical model from the fit table (not the video). The code owns the numbers."""
import json

from bw.cache import cache_key, cached
from bw.pricing import PRICES, cost_from_usage

MAX_OUTPUT_TOKENS = 4000
DEFAULT_MODEL, DEFAULT_EFFORT = "muse-wonder-1.0", "low"
ESTIMATE_USD = 0.10  # text-only call: a few thousand tokens in, a few hundred out

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["chosen_model", "reason", "physical_params", "caveats", "confidence"],
    "properties": {
        "chosen_model": {"type": "string"},
        "reason": {"type": "string"},
        "physical_params": {"type": "array", "items": {"type": "string"}},
        "caveats": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
    },
}

INSTRUCTIONS = """You are a physics referee. A phone video of one moving object was tracked and calibrated to metres; every candidate model below was least-squares fitted to the same x(t), y(t) samples (image y grows downward).
Choose the model that best explains the motion, using both the statistics (lower AIC is better; a delta_aic under ~2 is a tie) and physical sense (a swing along x is a pendulum, a vertical bob is a spring; a fitted g far from 9.8 m/s^2 argues against a gravity model unless the setup explains it).
Return chosen_model exactly as named in the table, a short reason, physical_params as names taken from that model's derived quantities to headline, caveats (setup or fit issues a careful experimenter would flag), and confidence 0-1.
Do not compute or restate numbers of your own; the table is the only source of numbers."""


class ChoiceRejected(ValueError):
    pass


def lowest_aic(fits):
    """Lowest AIC; ties (to 1e-6) go to the lower `prior` (the oscillator whose axis matches the motion)."""
    return min(fits, key=lambda f: (round(f["aic"], 6), f.get("prior", 0)))


def table(fits):
    """The compact candidate table sent to the model: no residual series."""
    return [{"model": f["model"], "n_params": f["k"], "rms_mm": round(f["rms"] * 1000, 3), "aic": round(f["aic"], 2),
             "delta_aic": round(f["delta_aic"], 2), "prior": f.get("prior", 0),
             "derived": {k: {"value": round(v["value"], 5), "se": round(v["se"], 5), "unit": v["unit"]} for k, v in f["derived"].items()}}
            for f in fits]


def build_prompt(fits, context):
    return f"{INSTRUCTIONS}\n\n# Setup\n{json.dumps(context, sort_keys=True)}\n\n# Candidate fits\n{json.dumps(table(fits), indent=1)}"


def _resolve(raw, fits, source):
    """Replace model-chosen names with the code's numbers; reject a model not in the table."""
    by = {f["model"]: f for f in fits}
    name = raw["chosen_model"]
    if name not in by:
        raise ChoiceRejected(f"chooser picked {name!r}, not in the fit table {sorted(by)}")
    derived = by[name]["derived"]
    names = raw.get("physical_params") or list(derived)
    caveats = list(raw.get("caveats", []))
    unknown = [n for n in names if n not in derived]
    if unknown:
        caveats.append(f"ignored parameter names not derived by {name}: {', '.join(unknown)}")
    return {"chosen_model": name, "reason": raw.get("reason", ""), "confidence": raw.get("confidence"),
            "physical_params": {n: derived[n] for n in names if n in derived}, "caveats": caveats, "source": source}


def judge_key(prompt, model=DEFAULT_MODEL, effort=DEFAULT_EFFORT):
    """Cache key of the model-choice call; the report footer recomputes it to show the prompt hash."""
    return cache_key(kind="phys_judge", model=model, prompt=prompt, effort=effort, schema=SCHEMA, max_output_tokens=MAX_OUTPUT_TOKENS)


def choose_model(client, fits, *, context=None, no_wonder=False, spend=None, model=DEFAULT_MODEL, effort=DEFAULT_EFFORT, note="phys judge"):
    """{chosen_model, reason, physical_params {name: {value, se, unit}}, caveats, confidence, source}.

    no_wonder: lowest AIC, no client needed. Otherwise one structured-output call, cached by prompt hash;
    spend is checked before and recorded after the request."""
    if no_wonder:
        best = lowest_aic(fits)
        return _resolve({"chosen_model": best["model"], "reason": f"lowest AIC (delta to next: "
                         f"{sorted(f['aic'] for f in fits)[1] - best['aic']:.1f})" if len(fits) > 1 else "only model",
                         "physical_params": [], "caveats": ["chosen by AIC alone, without a physics review"], "confidence": None},
                        fits, "lowest_aic")
    if model not in PRICES:
        raise ValueError(f"unpriced model {model!r}; known: {sorted(PRICES)}")
    prompt = build_prompt(fits, context or {})
    key = judge_key(prompt, model, effort)

    def produce():
        if spend is not None:
            spend.check(ESTIMATE_USD)
        resp = client.responses.create(
            model=model, reasoning={"effort": effort}, max_output_tokens=MAX_OUTPUT_TOKENS,
            text={"format": {"type": "json_schema", "name": "ModelChoice", "schema": SCHEMA}},
            input=[{"type": "message", "role": "user", "content": [{"type": "input_text", "text": prompt}]}])
        if spend is not None:
            spend.record(model, resp.usage, cost_from_usage(model, resp.usage), note)
        json.loads(resp.output_text)  # truncated or invalid JSON must not enter the cache
        return resp.output_text

    return _resolve(json.loads(cached(key, produce)), fits, "wonder")
