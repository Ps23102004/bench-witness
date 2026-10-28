"""Seller claims from the walkaround audio: Muse Voice Transcribe -> turns -> claims -> frame windows.

API facts (dev.meta.ai/docs/api-reference/voice/transcribe + /voice/schemas, read 2026-10-28):
  POST https://api.meta.ai/v1/asr/transcribe, multipart/form-data, Bearer auth, Accept: application/json.
  Parts: `request` (application/json) and `audio` (audio/wav; WAV mono PCM 16 or 24 kHz). NOT `file`.
  request JSON: {"model", "audioEncoding": "WAV" (required), "mode": PUSH_TO_TALK|ENDPOINTING|DIARIZATION,
                 "keywords": [str], "languageBias": [str]}.
  Response: {"sessionId", "transcript", "audioDurationMs", "turns": [...]}; `turns` is empty in PUSH_TO_TALK.
  Turn: {"turnId": int, "startMs": int, "endMs": int, "transcript": str, "speaker": str (DIARIZATION only)}.
  Limits: 10 min audio, 32 MB. Timestamps are onset/endpoint estimates, not acoustic boundaries.
snake_case (turn_id, start_ms, end_ms, text) is accepted defensively.
"""
import argparse
import json
import re
import subprocess
import wave
from pathlib import Path
from typing import NamedTuple

from bw import config
from bw.cache import cache_key, cached, file_sha256
from bw.pricing import VOICE_USD_PER_HOUR
from bw.spend import SPEND_PATH, SpendLog

try:
    from bw.car_panels import PANELS  # Task 2 owns the vocabulary
except ImportError:  # ponytail: copy of the Global Constraints list until Task 2 lands
    PANELS = ["front bumper", "hood", "windshield", "roof", "trunk lid", "rear bumper",
              "front-left door", "front-right door", "rear-left door", "rear-right door",
              "front-left fender", "front-right fender", "rear-left quarter", "rear-right quarter",
              "front-left wheel", "front-right wheel", "rear-left wheel", "rear-right wheel"]

URL = "https://api.meta.ai/v1/asr/transcribe"
MODEL = "muse-voice-transcribe-1.0"
DAMAGE = ("dent", "rust", "repaint", "scratch", "scuff", "crack", "ding", "damag", "repair", "accident", "chip", "bent", "fix")
NEGATORS = {"no", "not", "never", "without", "zero", "isnt", "wasnt", "hasnt", "havent", "doesnt", "dont", "didnt",
            "nothing", "none", "free"}
MAX_SECS, MAX_BYTES = 600, 32 * 1024 * 1024  # documented Voice API limits


class Turn(NamedTuple):
    turn_id: int
    text: str
    t_start_s: float
    t_end_s: float


class Claim(NamedTuple):
    idx: int
    text: str
    panel: str | None
    polarity: str
    t_start_s: float
    t_end_s: float
    status: str


def extract_audio(video_path) -> Path:
    """16 kHz mono wav next to the video: <run>/audio.wav."""
    out = Path(video_path).with_name("audio.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000", str(out)], check=True)
    return out


def _ms(d, *names):
    for n in names:
        if d.get(n) is not None:
            return float(d[n])
    return 0.0


def _turns(resp: dict) -> list[Turn]:
    return [Turn(int(t.get("turnId", t.get("turn_id", i + 1))), t.get("transcript", t.get("text", "")),
                 _ms(t, "startMs", "start_ms") / 1000, _ms(t, "endMs", "end_ms") / 1000)
            for i, t in enumerate(resp.get("turns") or [])]


def transcribe(client_http, wav_path, *, keywords=None, spend) -> list[Turn]:
    """ENDPOINTING transcribe; client_http.post(url, headers=, files=) is httpx-shaped. Cached by wav hash + keywords."""
    keywords = list(PANELS if keywords is None else keywords)
    req = {"model": MODEL, "audioEncoding": "WAV", "mode": "ENDPOINTING", "languageBias": ["English"], "keywords": keywords}
    with wave.open(str(wav_path)) as w:
        secs = w.getnframes() / w.getframerate()
    if secs > MAX_SECS or Path(wav_path).stat().st_size > MAX_BYTES:
        raise ValueError(f"{wav_path}: Voice API takes at most 10 min / 32 MB; split the audio first")

    def call():
        spend.check(secs / 3600 * VOICE_USD_PER_HOUR)
        files = {"request": (None, json.dumps(req), "application/json"),
                 "audio": (Path(wav_path).name, Path(wav_path).read_bytes(), "audio/wav")}
        r = client_http.post(URL, headers={"Authorization": f"Bearer {config.api_key()}", "Accept": "application/json"}, files=files)
        r.raise_for_status()
        body = json.dumps(r.json())  # parse before billing so a bad body is not logged as spend
        spend.record(MODEL, {"audio_seconds": secs}, secs / 3600 * VOICE_USD_PER_HOUR, note=f"voice {wav_path}")
        return body

    raw = cached(cache_key(model=MODEL, file=file_sha256(wav_path), req=req), call)
    return _turns(json.loads(raw))


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", s.lower().replace("-", " ")).split()


def _polarity(words):
    for i, w in enumerate(words):
        if w.startswith(DAMAGE) and not NEGATORS & set(words[:i]) and words[i + 1:i + 2] != ["free"]:
            return "damage"
    return "ok"


def claims_from_turns(turns) -> list[Claim]:
    out = []
    for i, t in enumerate(turns):
        words = _norm(t.text)
        hits = [p for p in PANELS if _has(words, _norm(p))]
        one = len(hits) == 1
        # polarity only from the clause naming the panel, so "hood is clean but the tires are scratched" stays ok
        clause = next((c for c in map(_norm, re.split(r"[,;]|\band\b|\bbut\b", t.text.lower())) if one and _has(c, _norm(hits[0]))), words)
        out.append(Claim(i, t.text, hits[0] if one else None, _polarity(clause), t.t_start_s, t.t_end_s, "mapped" if one else "unmapped"))
    return out


def _has(words, sub):
    return any(words[i:i + len(sub)] == sub for i in range(len(words) - len(sub) + 1))


def frame_window(claim, fps, pad_s=2.0) -> tuple[int, int]:
    return max(0, round((claim.t_start_s - pad_s) * fps)), round((claim.t_end_s + pad_s) * fps)


def write_claims(path, claims):
    Path(path).write_text(json.dumps([c._asdict() for c in claims], indent=2))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("video")
    a = ap.parse_args()
    import httpx
    wav = extract_audio(a.video)
    with httpx.Client(timeout=120) as h:
        turns = transcribe(h, wav, spend=SpendLog(SPEND_PATH))
    claims = claims_from_turns(turns)
    write_claims(Path(a.video).with_name("claims.json"), claims)
    print(f"{len(claims)} claims, {sum(c.status == 'mapped' for c in claims)} mapped")


if __name__ == "__main__":
    main()
