# /// script
# requires-python = ">=3.11"
# dependencies = ["openai>=1.40"]
# ///
"""Price ONE Muse Wonder (or Spark) video call and project the ablation budget.

Usage:
  # key: $MODEL_API_KEY, or Keychain item "meta-model-api" (security add-generic-password -s meta-model-api -a "$USER" -w)
  uv run scripts/price_probe.py runs/r01/video.mp4
  uv run scripts/price_probe.py runs/r01/video.mp4 --model muse-spark-1.3
  uv run scripts/price_probe.py --selftest   # checks the cost math, no API call

Writes probe-results/<timestamp>.json (gitignored) with usage, cost and the raw verdict.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("BW_UNSEALED", "1")  # probe predates the seal
from bw.pricing import ABLATION_CAP_USD, PRICES, cost_usd, runs_affordable  # noqa: E402

PROTOCOL = Path(__file__).resolve().parent.parent / "protocol" / "serial-dilution-v1.md"

PROMPT = """You are auditing a lab technician against a written protocol.
The protocol is below. Watch the video and decide, for every step 1-15, whether it was
DONE, SKIPPED, or OUT_OF_ORDER, with the time in seconds where you saw it (null if skipped).
Then list deviations using only these codes: SKIP_MIX, TIP_REUSE, WRONG_SOURCE, ORDER_SWAP,
SKIP_TUBE, NO_GLOVES. Reply with JSON only:
{"steps":[{"step":1,"status":"DONE","t_s":3.5,"confidence":0.9}],
 "deviations":[{"code":"SKIP_MIX","step":8,"t_s":72.0,"evidence":"..."}]}

PROTOCOL:
"""


def video_seconds(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        return float(out)
    except (OSError, subprocess.CalledProcessError, ValueError):
        return None


def selftest():
    # 100k uncached input + 5k output on Wonder = 0.40 + 0.10
    assert abs(cost_usd("muse-wonder-1.0", 100_000, 0, 5_000) - 0.50) < 1e-9
    # cached tokens billed at the cached rate, not double-counted
    assert abs(cost_usd("muse-wonder-1.0", 100_000, 100_000, 0) - 0.02) < 1e-9
    assert runs_affordable(0.50) == 90
    assert runs_affordable(5.0) == 9
    assert runs_affordable(0) == 0
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="?", type=Path)
    ap.add_argument("--model", default="muse-wonder-1.0", choices=sorted(PRICES))
    ap.add_argument("--effort", default="medium", help="reasoning effort: minimal|low|medium|high|max")
    ap.add_argument("--keep-file", action="store_true", help="do not delete the uploaded video afterwards")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        return selftest()
    if not args.video or not args.video.is_file():
        sys.exit("give a path to an .mp4 (video understanding supports mp4 only)")
    if args.video.suffix.lower() != ".mp4":
        sys.exit("mp4 only; convert with: ffmpeg -i in.mov -c:v libx264 -an out.mp4")
    from bw.config import client as make_client

    client = make_client()  # $MODEL_API_KEY or Keychain item "meta-model-api"
    secs = video_seconds(args.video)
    size_mb = args.video.stat().st_size / 1e6
    print(f"video: {args.video} ({size_mb:.1f} MB, {secs or '?'} s), model: {args.model}")

    with args.video.open("rb") as f:
        up = client.files.create(file=f, purpose="user_data")
    try:
        t0 = time.time()
        resp = client.responses.create(
            model=args.model,
            reasoning={"effort": args.effort},
            max_output_tokens=8000,
            input=[{
                "type": "message",
                "role": "user",
                "content": [
                    {"type": "input_text", "text": PROMPT + PROTOCOL.read_text()},
                    {"type": "input_file", "file_id": up.id},
                ],
            }],
        )
        latency = time.time() - t0
    finally:
        if not args.keep_file:
            client.files.delete(up.id)

    u = resp.usage
    in_tok = u.input_tokens
    cached = getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0
    out_tok = u.output_tokens
    reasoning = getattr(getattr(u, "output_tokens_details", None), "reasoning_tokens", 0) or 0
    usd = cost_usd(args.model, in_tok, cached, out_tok)

    print(f"latency: {latency:.1f}s")
    print(f"tokens: input {in_tok} (cached {cached}), output {out_tok} (reasoning {reasoning})")
    if secs:
        print(f"input tokens per video second (incl. ~protocol text): {in_tok / secs:.0f}")
    print(f"COST THIS CALL: ${usd:.4f}")
    print(f"runs that fit the ${ABLATION_CAP_USD:.0f} ablation cap (2 arms): {runs_affordable(usd)}")
    gate = "PASS" if usd < 3 else ("OK (under $5 max)" if usd < 5 else "FAIL: shorten clips or triage with Spark")
    print(f"roast-room price gate (<$3 target, $5 max): {gate}")

    out_dir = Path(__file__).resolve().parent.parent / "probe-results"
    out_dir.mkdir(exist_ok=True)
    rec = {
        "model": args.model, "effort": args.effort, "video": str(args.video), "video_s": secs,
        "size_mb": size_mb, "latency_s": latency, "usage": u.model_dump(), "cost_usd": usd,
        "output_text": resp.output_text,
    }
    path = out_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-{args.model}.json"
    path.write_text(json.dumps(rec, indent=2))
    print(f"saved: {path}")


if __name__ == "__main__":
    main()
