"""Voice notebook (EXPLORATORY, docs/phys-protocol-v1.md section 3): the operator says the string length, ball diameter and
mass out loud on the glasses audio; Muse Voice Transcribe -> one text-only structured-output call -> numbers.

uv run python -m bw.phys.notebook raw/G1.mp4 --out runs/G1/spoken.json [--typed-row G1] [--no-llm]

Speech is compared with the tape values typed in docs/phys-data.md and never used as ground truth. The model sees only
the transcript, never the video, and returns value+unit+quote; unit conversion and the plausibility check are code."""
import argparse
import json
import math
import re
import shutil
from pathlib import Path

from bw.cache import cache_key, cached
from bw.config import REPO, client as make_client
from bw.phys.scoreboard import parse_data
from bw.pricing import PRICES, cost_from_usage
from bw.spend import SPEND_PATH, SpendLog
from bw.voice_claims import extract_audio, transcribe

MODEL = "muse-wonder-1.0"
MAX_OUTPUT_TOKENS = 4000
ESTIMATE_USD = 0.05  # a transcript of a few hundred tokens in, a short JSON out
KEYWORDS = ["string", "length", "centimetres", "metres", "millimetres", "ball", "diameter", "mass", "grams", "pendulum", "card"]

# output key -> (schema key, unit -> factor into the output unit, plausible range in the output unit, tolerance in the output unit)
FIELDS = {
    "length_m": ("length", {"mm": 1e-3, "cm": 1e-2, "m": 1.0}, (0.05, 3.0), 0.001),            # 1 mm
    "ball_diameter_mm": ("ball_diameter", {"mm": 1.0, "cm": 10.0, "m": 1000.0}, (5.0, 200.0), 1.0),  # 1 mm
    "mass_kg": ("mass", {"g": 1e-3, "kg": 1.0}, (0.001, 5.0), 0.001),                           # 1 g
}
ALIASES = {"millimetre": "mm", "millimetres": "mm", "millimeter": "mm", "millimeters": "mm", "centimetre": "cm", "centimetres": "cm",
           "centimeter": "cm", "centimeters": "cm", "metre": "m", "metres": "m", "meter": "m", "meters": "m",
           "gram": "g", "grams": "g", "kilogram": "kg", "kilograms": "kg"}

_FIELD = {"type": "object", "additionalProperties": False, "required": ["value", "unit", "quote"],
          "properties": {"value": {"type": ["number", "null"]}, "unit": {"type": ["string", "null"]}, "quote": {"type": ["string", "null"]}}}
SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["length", "ball_diameter", "mass", "notes", "confidence"],
    "properties": {"length": _FIELD, "ball_diameter": _FIELD, "mass": _FIELD, "notes": {"type": "string"},
                   "confidence": {"type": "number", "minimum": 0, "maximum": 1}},
}

INSTRUCTIONS = """Below is a transcript of someone speaking while setting up a pendulum experiment. Extract three measurements, only if they are explicitly said:
- length: the length of the pendulum string.
- ball_diameter: the diameter of the ball.
- mass: the mass of the ball.
For each, return value exactly as spoken, unit exactly as spoken (mm, cm or m for length and diameter; g or kg for mass), and quote: the words from the transcript, copied verbatim, that state it. Do NOT convert units and do not compute anything.
Use null for value, unit and quote when a measurement is not said. If the speaker corrects themselves, use the final value. Ignore every other number (distances to the camera, frame rates, the credit card width).
notes: one short sentence about anything ambiguous, else an empty string. confidence: 0 to 1 that all three extractions are right."""


def build_prompt(transcript):
    return f"{INSTRUCTIONS}\n\n# Transcript\n{transcript}"


def _canon(unit):
    u = (unit or "").strip().lower().rstrip(".")
    return ALIASES.get(u, u)


def _norm(s):
    return " ".join(re.sub(r"[^a-z0-9. ]", " ", s.lower()).split())


def _accept(key, value, unit, quote, transcript, notes):
    """Convert value+unit to the field's unit; None (and a note) when the unit, quote or magnitude is not believable."""
    label = key.rsplit("_", 1)[0]
    if value is None:
        return None
    _, factors, (lo, hi), _ = FIELDS[key]
    u = _canon(unit)
    if u not in factors:
        notes.append(f"{label}: unit {unit!r} not understood, value dropped")
        return None
    if quote is not None and _norm(quote) not in _norm(transcript):
        notes.append(f"{label}: quote not found in the transcript, value dropped")
        return None
    if not math.isfinite(value):
        notes.append(f"{label}: implausible value {value!r}, dropped")
        return None
    v = value * factors[u]
    if not lo <= v <= hi:
        notes.append(f"{label}: implausible value {value:g} {u} (accepted range {lo:g} to {hi:g} {key.rsplit('_', 1)[1]}), dropped")
        return None
    return v


def _result(source, transcript, found, notes, confidence, model=None):
    """found: key -> (value, unit, quote); the single place where conversion and rejection happen."""
    out = {"source": source, "model": model, "transcript": transcript}
    quotes = {}
    for key in FIELDS:
        value, unit, quote = found.get(key, (None, None, None))
        out[key] = _accept(key, value, unit, quote, transcript, notes)
        quotes[key] = quote if out[key] is not None else None
    return {**out, "notes": notes, "confidence": confidence, "source_quote_per_field": quotes}


# ---- extraction ------------------------------------------------------------------------------------------------------

_NUM = r"(\d+(?:\.\d+)?)"
_UNIT = r"(millimet(?:re|er)s?|centimet(?:re|er)s?|met(?:re|er)s?|kilograms?|grams?|mm|cm|kg|g)\b"
_PATTERNS = {"length_m": r"(?:length|string)", "ball_diameter_mm": r"diameter", "mass_kg": r"(?:mass|weigh(?:s|t))"}


def _regex(transcript, notes):
    found = {}
    for key, word in _PATTERNS.items():
        hits = list(re.finditer(rf"\b{word}\b[^0-9.]{{0,25}}?{_NUM}\s*{_UNIT}", transcript, re.I))
        if hits:
            m = hits[-1]
            found[key] = (float(m[1]), m[2], m[0])
            if len(hits) > 1:
                notes.append(f"{key.rsplit('_', 1)[0]}: said {len(hits)} times, used the last")
    return found


def _llm(transcript, client, spend, model, effort, note):
    prompt = build_prompt(transcript)
    key = cache_key(kind="phys_notebook", model=model, prompt=prompt, effort=effort, schema=SCHEMA, max_output_tokens=MAX_OUTPUT_TOKENS)

    def produce():
        if spend is not None:
            spend.check(ESTIMATE_USD)
        resp = (client or make_client()).responses.create(
            model=model, reasoning={"effort": effort}, max_output_tokens=MAX_OUTPUT_TOKENS,
            text={"format": {"type": "json_schema", "name": "SpokenMeasurements", "schema": SCHEMA}},
            input=[{"type": "message", "role": "user", "content": [{"type": "input_text", "text": prompt}]}])
        if spend is not None:
            spend.record(model, resp.usage, cost_from_usage(model, resp.usage), note)
        json.loads(resp.output_text)  # truncated or invalid JSON must not enter the cache
        return resp.output_text

    return json.loads(cached(key, produce))


def spoken_from_transcript(transcript, *, client=None, no_llm=False, spend=None, model=MODEL, effort="low", note="phys notebook"):
    """{source, model, transcript, length_m, ball_diameter_mm, mass_kg, notes [str], confidence, source_quote_per_field}.
    Null for anything not said (or not believable). no_llm: regex only, no model call. One cached call otherwise."""
    transcript = (transcript or "").strip()
    notes = []
    if not transcript:
        return _result("regex" if no_llm else "llm", transcript, {}, ["no speech transcribed"], None, None if no_llm else model)
    if no_llm:
        return _result("regex", transcript, _regex(transcript, notes), notes, None)
    if model not in PRICES:
        raise ValueError(f"unpriced model {model!r}; known: {sorted(PRICES)}")
    raw = _llm(transcript, client, spend, model, effort, note)
    found = {key: (raw[sk]["value"], raw[sk]["unit"], raw[sk]["quote"]) for key, (sk, *_) in FIELDS.items()}
    if raw.get("notes"):
        notes.append(raw["notes"])
    return _result("llm", transcript, found, notes, raw.get("confidence"), model)


# ---- agreement with the typed tape values ----------------------------------------------------------------------------

def typed_values(data_text, row_id):
    """{length_m (tape, pivot to ball top), ball_diameter_mm, mass_kg} for one row of docs/phys-data.md (None when unfilled)."""
    data = parse_data(data_text)
    clip = next((c for c in data["clips"] if c["id"] == row_id), None)
    if clip is None:
        raise SystemExit(f"no row {row_id!r} in the data file (rows: {', '.join(c['id'] for c in data['clips'])})")
    mass = None
    header = None
    for line in data_text.splitlines():
        if not line.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = [c.lower() for c in cells] if cells[0].lower() == "id" else None
        elif cells[0] == row_id:
            i = next((i for i, c in enumerate(header) if "mass" in c), None)
            if i is not None and i < len(cells) and re.fullmatch(r"\d+(?:\.\d+)?", cells[i]):
                mass = float(cells[i])
            break
    if mass is None:  # site header: "Ball: mass (g) 59, ..."
        m = re.search(r"mass\s*(?:\([^)]*\))?\s*:?\s*(\d+(?:\.\d+)?)", data_text.split("| id", 1)[0], re.I)
        mass = float(m[1]) / 1000 if m else None
    return {"length_m": clip["length_m"], "ball_diameter_mm": data["diameter_mm"], "mass_kg": mass}


def agreement(spoken, typed):
    """Per field: spoken, typed, abs_diff (field unit), pct_diff (of typed), tol (1 mm / 1 g), within_tol."""
    out = {}
    for key, (_, _, _, tol) in FIELDS.items():
        s, t = spoken.get(key), typed.get(key)
        if s is None or t is None:
            out[key] = {"spoken": s, "typed": t, "within_tol": None, "tol": tol,
                        "reason": "not said in the audio" if s is None else "not typed in the data file"}
            continue
        d = round(abs(s - t), 9)  # 0.501 - 0.5 must count as exactly 1 mm
        out[key] = {"spoken": s, "typed": t, "abs_diff": d, "pct_diff": d / t * 100 if t else None, "tol": tol, "within_tol": d <= tol}
    return out


# ---- CLI -------------------------------------------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="Voice notebook: spoken length, ball diameter and mass from a video's audio (EXPLORATORY).")
    ap.add_argument("video")
    ap.add_argument("--out", required=True, help="e.g. runs/G1/spoken.json; the audio is kept next to it")
    ap.add_argument("--typed-row", help="row id in the data file (e.g. G1): add per-field agreement with the typed tape values")
    ap.add_argument("--data", default=REPO / "docs" / "phys-data.md")
    ap.add_argument("--no-llm", action="store_true", help="regex extraction, no model call (the transcription itself is still one cached Voice call)")
    ap.add_argument("--model", choices=list(PRICES), default=MODEL)
    ap.add_argument("--cap-usd", type=float)
    ap.add_argument("--spend-log", default=SPEND_PATH)
    a = ap.parse_args(argv)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    wav = Path(extract_audio(a.video))
    if wav.resolve().parent != out.parent.resolve():  # raw/audio.wav would be shared by every clip; keep it with the run
        wav = Path(shutil.move(str(wav), out.parent / "audio.wav"))
    spend = SpendLog(a.spend_log, **({} if a.cap_usd is None else {"cap_usd": a.cap_usd}))
    try:
        import httpx
    except ImportError:  # this venv ships httpx2 (what openai uses); same Client.post API
        import httpx2 as httpx
    with httpx.Client(timeout=120) as h:
        turns = transcribe(h, wav, keywords=KEYWORDS, spend=spend)
    spoken = spoken_from_transcript(" ".join(t.text for t in turns), no_llm=a.no_llm, spend=spend, model=a.model, note=f"notebook {out}")
    if a.typed_row:
        spoken["typed_row"] = a.typed_row
        spoken["agreement"] = agreement(spoken, typed_values(Path(a.data).read_text(), a.typed_row))
    out.write_text(json.dumps(spoken, indent=2))
    got = {k: spoken[k] for k in FIELDS if spoken[k] is not None}
    print(f"speech, not ground truth: {got or 'nothing extracted'} -> {out}")
    for n in spoken["notes"]:
        print(f"  note: {n}")
    for k, v in spoken.get("agreement", {}).items():
        print(f"  {k}: " + (f"spoken {v['spoken']:g} vs typed {v['typed']:g}, diff {v['abs_diff']:g} ({v['pct_diff']:.2f}%), {'within' if v['within_tol'] else 'outside'} {v['tol']:g}" if v["within_tol"] is not None else v["reason"]))


if __name__ == "__main__":
    main()
