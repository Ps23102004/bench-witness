"""Judge: Muse Wonder/Spark audits a bench video against the protocol and returns a Verdict (structured output)."""
import argparse
import json
import sys
from pathlib import Path

from bw.cache import cache_key, cached, file_sha256
from bw.cost import CACHE_HINTS
from bw.pricing import PRICES, cost_from_usage
from bw.spend import SpendLog

CODES = ["SKIP_MIX", "TIP_REUSE", "WRONG_SOURCE", "ORDER_SWAP", "SKIP_TUBE", "NO_GLOVES"]
STATUSES = ["DONE", "SKIPPED", "OUT_OF_ORDER"]
PROTOCOL_PATH = Path(__file__).resolve().parent.parent / "protocol" / "serial-dilution-v1.md"
DEFAULT_ESTIMATE_USD = 3.0
MAX_OUTPUT_TOKENS = 8000

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["steps", "deviations"],
    "properties": {
        "steps": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["step", "status", "t_s", "confidence"],
            "properties": {
                "step": {"type": "integer", "minimum": 1, "maximum": 15},
                "status": {"type": "string", "enum": STATUSES},
                "t_s": {"type": ["number", "null"]},
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            }}},
        "deviations": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["code", "step", "t_s", "evidence"],
            "properties": {
                "code": {"type": "string", "enum": CODES},
                "step": {"type": "integer", "minimum": 1, "maximum": 15},
                "t_s": {"type": ["number", "null"]},
                "evidence": {"type": "string"},
            }}},
    },
}

INSTRUCTIONS = """You are auditing a technician performing a bench protocol on video. Compare what the video shows against the protocol below.
Report every one of the 15 steps with status DONE, SKIPPED or OUT_OF_ORDER, the video time t_s (seconds) when it happens (null if it never does), and your confidence 0-1.
Report deviations only when you see real evidence, using exactly these codes: SKIP_MIX, TIP_REUSE, WRONG_SOURCE, ORDER_SWAP, SKIP_TUBE, NO_GLOVES. Give the protocol step number, the time t_s the deviation becomes visible (null if unknown), and one sentence of evidence.
A clean run has an empty deviations list. Do not invent deviations."""

EVENTS_NOTE = """Below is an event log from an object tracker run on the same video (times in seconds). The events are evidence, not ground truth: the tracker can lose, swap or hallucinate objects. Use them together with the video.
Format: t_start-t_end kind object->target conf"""


def events_timeline(events):
    """One plain-text line per event."""
    lines = []
    for e in events:
        t0 = e.get("t_start_s", e.get("t_s", 0.0))
        t1 = e.get("t_end_s", t0)
        obj = e.get("object", "?")
        tgt = f"->{e['target']}" if e.get("target") else ""
        lines.append(f"{t0:.1f}-{t1:.1f} {e.get('kind', '?')} {obj}{tgt} {float(e.get('confidence') or 0):.2f}")
    return "\n".join(lines)


def build_prompt(protocol_md, arm, events=None):
    prompt = f"{INSTRUCTIONS}\n\n# Protocol\n\n{protocol_md}"
    if arm == "events":
        prompt += f"\n\n# Tracker events\n\n{EVENTS_NOTE}\n{events_timeline(events or [])}"
    return prompt


def _estimate(spend, model):
    """Largest recorded cost for this model, else DEFAULT_ESTIMATE_USD."""
    last = None
    if spend.path.exists():
        for line in spend.path.read_text().splitlines():
            if line.strip():
                rec = json.loads(line)
                if rec.get("model") == model:
                    last = max(last or 0.0, rec["cost_usd"])
    return last if last is not None else DEFAULT_ESTIMATE_USD


def judge(client, video_path, protocol_md, *, arm="video_only", events=None, model="muse-wonder-1.0",
          effort="medium", spend=None, run_dir=None, keep_file=False):
    """Return the Verdict dict. Cached by model/arm/prompt/file hash/effort; spend is checked before the request."""
    if arm not in ("video_only", "events"):
        raise ValueError(f"unknown arm {arm!r}")
    if arm == "events" and events is None:
        raise ValueError("arm 'events' needs events")
    if model not in PRICES:
        raise ValueError(f"unpriced model {model!r}; known: {sorted(PRICES)}")
    spend = spend or SpendLog()
    prompt = build_prompt(protocol_md, arm, events)
    key = cache_key(kind="judge", model=model, arm=arm, prompt=prompt, file=file_sha256(video_path), effort=effort,
                    schema=SCHEMA, max_output_tokens=MAX_OUTPUT_TOKENS)

    def produce():
        spend.check(_estimate(spend, model))
        with open(video_path, "rb") as f:
            up = client.files.create(file=f, purpose="user_data")
        try:
            resp = client.responses.create(
                model=model,
                reasoning={"effort": effort},
                max_output_tokens=MAX_OUTPUT_TOKENS,
                text={"format": {"type": "json_schema", "name": "Verdict", "schema": SCHEMA}},
                input=[{"type": "message", "role": "user", "content": [
                    {"type": "input_text", "text": prompt},
                    {"type": "input_file", "file_id": up.id}]}],
                **CACHE_HINTS,
            )
        finally:
            if not keep_file:
                try:
                    client.files.delete(up.id)
                except Exception as e:  # a failed delete must not lose the spend record or hide the real error
                    print(f"warning: could not delete {up.id}: {e}", file=sys.stderr)
        # note carries the full video path: ablation._spend_by_arm reads the run dir from it
        spend.record(model, resp.usage, cost_from_usage(model, resp.usage), f"judge {arm} {video_path}")
        json.loads(resp.output_text)  # truncated or invalid JSON must not enter the cache
        return resp.output_text

    verdict = json.loads(cached(key, produce))
    if run_dir is not None:
        (Path(run_dir) / f"verdict.{arm}.json").write_text(json.dumps(verdict, indent=2))
    return verdict


def main():
    ap = argparse.ArgumentParser(description="Judge one run directory.")
    ap.add_argument("run_dir")
    ap.add_argument("--arm", choices=["video_only", "events"], default="video_only")
    ap.add_argument("--model", choices=list(PRICES), default="muse-wonder-1.0")
    ap.add_argument("--effort", choices=["minimal", "low", "medium", "high", "max"], default="medium")
    a = ap.parse_args()
    run = Path(a.run_dir)
    events = None
    if a.arm == "events":
        events = json.loads((run / "events.json").read_text())
        events = events["events"] if isinstance(events, dict) else events
    from bw.config import client
    v = judge(client(), run / "video.mp4", PROTOCOL_PATH.read_text(), arm=a.arm, events=events,
              model=a.model, effort=a.effort, run_dir=run,
              spend=SpendLog())
    print(json.dumps(v, indent=2))


if __name__ == "__main__":
    main()
