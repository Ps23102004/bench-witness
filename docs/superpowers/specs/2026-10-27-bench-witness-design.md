# Bench Witness: design (2026-10-27)

## Intent
A camera watches someone run a written bench protocol. Bench Witness says, per step, DONE / SKIPPED / OUT_OF_ORDER with a timestamp, lists deviations by code, and shows the masked clip that proves it. First user: a TA or lab trainer who watches thirty students skip the same step every week. Entry for the Meta Global AI Developer Hackathon (Indie track, due Nov 4 9 PM ET), judged Impact 30 / Use of Meta tooling 25 / Technical depth 20 / Demo 25.

The claim the project must earn by Oct 29 (gate 1): SAM 3.1 object events plus a Muse Wonder judge catch deviations that a video-only Wonder judge misses, with no extra false flags on clean runs. If the ablation does not show that, SAM becomes evidence rendering only, and the project pivots to Video Lab on the same SAM pipeline.

## Goals
- Two judge arms over the same 12 filmed runs: `video_only` (Wonder sees video + protocol) and `events` (Wonder sees video + protocol + SAM event log). Scoreboard: catches, misses, false flags, timestamp error, cost.
- Every API response cached on disk by content hash, so a rerun of the ablation costs $0.
- Spend log, one line per call, with a hard cap that stops the run before the card is charged.
- A rendered overlay clip (boxes + labels + event ticks) so a human can see what SAM saw.

## Non-goals (this week)
Voice Transcribe channel (after gate 1), web UI and timeline (after gate 2), live demo path (Nov 1), any multi-protocol generality, real-time processing.

## Anti-goals
A false SKIPPED on a clean run shown to a lab person. Any confidential data. Spending past the cap.

## Constraints
Solo builder, Python 3.11+, `uv`, repo `~/Developer/bench-witness`. Meta Model API only (see `docs/meta-api-notes.md`). Budget rule: $15 probe, $90 ablation, $30 demo, $15 reserve. Protocol and run plan: `protocol/serial-dilution-v1.md`. Labels are written before any model runs (`runs/rNN/labels.yaml`, template in `runs/labels.template.yaml`).

## Decided
- Objects tracked by SAM, one concept prompt per object: `gloved hand`, `dropper`, `black cup` (stock), `red tube`, `orange tube`, `yellow tube`, `green tube`, `blue bottle` (water), `white box` (tip box), `purple cup` (waste). Same-color trap run uses two `gray tube` matches and keeps them apart by SAM object id.
- Events are derived from box geometry per frame, not from masks: `dropper` box centre inside the expanded box of a tube/cup = `OVER`; a tube's box centre moving more than a threshold from its resting position = `LIFTED`; `hand` present = `GLOVES_ON` once per run. Event = `{t_s, kind, object, target?, confidence}`; consecutive frames collapse into one event with `t_start_s`/`t_end_s`.
- Verdict JSON (both arms, structured output):
  `{"steps":[{"step":1,"status":"DONE|SKIPPED|OUT_OF_ORDER","t_s":3.5|null,"confidence":0.9}], "deviations":[{"code":"SKIP_MIX|TIP_REUSE|WRONG_SOURCE|ORDER_SWAP|SKIP_TUBE|NO_GLOVES","step":8,"t_s":72.0|null,"evidence":"..."}]}`
- A deviation is a catch when `code` and `step` match a label; timestamp error is `|t_s - label.t_start_s|`. A deviation on a clean run, or with a code+step not in the labels, is a false flag.
- Gate 1 passes when the `events` arm has at least one catch the `video_only` arm missed across the first 4 runs, and no more false flags than `video_only`.

## Module contracts (package `bw/`)
- `bw/pricing.py`: `PRICES`, `cost_usd(model, input_tokens, cached_tokens, output_tokens)`, `sam_cost_usd(frames)`.
- `bw/spend.py`: `SpendLog(path="spend.jsonl", cap_usd=90.0)`; `.record(model, usage_dict, cost_usd, note)`; `.total()`; `.check(next_cost_estimate)` raises `SpendCapExceeded` before a call would cross the cap.
- `bw/cache.py`: `cached(key: str, producer: Callable[[], str]) -> str` storing under `cache/<sha256>.txt`; key includes model, prompt, file hash, metadata.
- `bw/sam_events.py`: `segment_video(client, video_path, concept, *, file_id=None) -> VideoSegmentationResult` (streams, caches `raw_output`); `tracks_from_result(result, fps) -> dict[object_id, list[Box]]`; `extract_events(tracks_by_concept, fps, frame_size) -> list[Event]`; `write_events(path, events)`; CLI `uv run python -m bw.sam_events runs/r01/video.mp4` writes `runs/r01/sam/<concept>.txt` and `runs/r01/events.json`.
- `bw/judge.py`: `judge(client, video_path, protocol_md, *, arm="video_only"|"events", events=None, model="muse-wonder-1.0", effort="medium") -> Verdict` using structured output; records spend; caches by hash; CLI `uv run python -m bw.judge runs/r01 --arm events`.
- `bw/ablation.py`: `load_labels(run_dir)`, `score(verdict, labels) -> {catches, misses, false_flags, t_err}`; `run_ablation(run_dirs, arms=("video_only","events"))` writes `results/scoreboard.json` and `results/scoreboard.md`; prints gate-1 verdict; CLI `uv run python -m bw.ablation runs/r01 runs/r02 ...`.
- `bw/render.py`: `render_overlay(video_path, sam_dir, events_path, out_path)` draws boxes and labels per frame plus an event strip (ffmpeg frame extraction + Pillow + ffmpeg encode); CLI `uv run python -m bw.render runs/r01`.
- Tests under `tests/`, pytest, no network: fixture wire lines for SAM, fake OpenAI client objects for the judge, synthetic tracks for events.

## Left to the builder
Thresholds (expansion factor for OVER, lift distance), debounce lengths, exact prompt wording, overlay styling, whether `events` arm sends the events as JSON or a plain text log (pick the one that scores better in the first 4 runs).
