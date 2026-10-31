"""One spoken sentence from prediction.json, played through the glasses over Bluetooth (macOS `say`).

uv run python -m bw.speak runs/D01 [--no-llm]
"""
import argparse
import json
import shutil
import subprocess
from pathlib import Path

from bw.pricing import cost_from_usage
from bw.spend import SpendLog

MODEL = "muse-spark-1.3"


def template(zones) -> str:
    hit = [z for z, c in zones.items() if c == "contaminated"]
    unk = [z for z, c in zones.items() if c == "unverifiable"]
    s = (f"Likely contaminated: {', '.join(hit)}." if hit else "No contamination seen.")
    return s + (f" Could not see: {', '.join(unk)}." if unk else "")


def _ok(text, zones):
    """Every contaminated zone named; 'clean' never said while a zone is unverifiable; at most 25 words."""
    t = text.lower()
    return (all(z in t for z, c in zones.items() if c == "contaminated") and len(text.split()) <= 25
            and not ("clean" in t and "unverifiable" in zones.values()))


def sentence(zones, client=None, spend=None) -> str:
    if client is None:
        return template(zones)
    spend = spend or SpendLog()
    spend.check(0.01)
    resp = client.responses.create(model=MODEL, max_output_tokens=120, input=[{"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": "Say this glove-removal result to the wearer in one calm sentence of at most 25 words. Name every "
                                       "contaminated zone exactly as written. Never call an unverifiable zone clean.\n" + json.dumps(zones)}]}])
    spend.record(MODEL, resp.usage, cost_from_usage(MODEL, resp.usage), "glow speak")
    text = resp.output_text.strip()
    return text if _ok(text, zones) else template(zones)  # a sentence that drops a zone is never spoken


def speak(run_dir, client=None) -> str:
    rd = Path(run_dir)
    text = sentence(json.loads((rd / "prediction.json").read_text())["zones"], client)
    (rd / "verdict.txt").write_text(text + "\n")
    if shutil.which("say"):
        subprocess.run(["say", "-o", str(rd / "verdict.m4a"), "--data-format=aac", text], check=True)
        subprocess.run(["afplay", str(rd / "verdict.m4a")], check=False)  # to the Mac's sound output (the glasses); never blocks the run
    else:
        print("warning: macOS `say` not found; wrote verdict.txt only")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser(description="Speak the sealed prediction.")
    ap.add_argument("run_dir")
    ap.add_argument("--no-llm", action="store_true")
    a = ap.parse_args(argv)
    client = None
    if not a.no_llm:
        from bw.config import client as make_client
        client = make_client()
    print(speak(a.run_dir, client))


if __name__ == "__main__":
    main()
