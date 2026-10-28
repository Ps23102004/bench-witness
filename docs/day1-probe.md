# Day-1 price probe (2026-10-27)

Clip: synthetic `testsrc2`, 120 s, 1920x1080, 30 fps, 41 MB mp4 (faststart). Protocol text attached to the judge prompt. Real receipts: `probe-results/*.json`.

| Call | Input tokens | Output tokens | Latency | Cost | Notes |
|---|---|---|---|---|---|
| muse-spark-1.3, effort low | 32,843 | 1,311 (718 reasoning) | 22.8 s | $0.047 | ~250 video tokens per second of 1080p30 |
| muse-wonder-1.0, effort medium | 32,843 | 1,350 (805 reasoning) | 21.1 s | $0.158 | same input token count as Spark |
| sam-3.1, concept "red square", video | n/a | n/a | 115 s | $0.720 | `usage.video_frames_processed` = 3600: every frame is billed; zero matches returned an empty output_text |

Total probe spend: $0.93 of the $15 probe bucket.

## What this changes
- Judge cost is a non-issue: 12 runs x 2 arms x ~$0.20 = about $5. Effort "high" on Wonder is affordable if it helps.
- SAM is the cost driver and the latency driver. Per concept per clip: frames x $0.0002, minimum 50 frames.
  - 30 fps, 150 s, 10 concepts, 12 runs = 45,000 frames/run = $9/run = $108 total. Over the $90 cap.
  - **Decision: downsample to 10 fps before SAM** (`ffmpeg -i video.mp4 -r 10 -vf scale=1280:-2 -an sam-input.mp4`): 1,500 frames/run/concept = $3/run = $36 for 12 runs. Events last seconds, so 10 fps loses nothing. Keep the 30 fps original for the Wonder judge and the overlay render.
  - Further cut if needed: segment the four stationary containers (stock cup, waste cup, tip box, water bottle) on still frames every 10 s with image calls ($0.0025 each) and only track dropper, hand and the four tubes in video. Not needed yet.
- Latency: one SAM video call took 115 s for 3,600 frames. At 10 fps, expect ~40-50 s per concept; 10 concepts per run sequential = ~8 min. Run concepts concurrently (rate limit is 3,000 RPM) and cache every raw response.
- Seats' cost assumptions in the roast ($0.40 to $5 per Wonder video call) were all high; the budget rule stays, the risk moved from Wonder to SAM frame count.

Gate for Oct 27 (price under $3 target, $5 max): PASS.

## Live smoke test of the built pipeline (same day, after the build)
Synthetic 12 s clip, red square sliding over gray, run through the real CLI `uv run python -m bw.sam_events runs/r00/video.mp4 --concepts "red square"`:
- `sam-input.mp4` made at 10 fps 1280x720 (122 frames); upload, stream, `usage.video_frames_processed` = 122, $0.024 recorded in `spend.jsonl`, raw text cached under `sam/red square.txt`, `events.json` written.
- 122 frame lines with indices 0..121: SAM's frame index equals the input frame index, so `t = frame / 10` holds.
- Boxes track the square within 1-2 frames (x1 80 -> 1035 across the clip), confidence 0.957, `w=1280;h=720` as displayed.
- `uv run python -m bw.render runs/r00` draws the box on the square at the right time (30 fps source frame -> 10 fps SAM frame mapping) with the event strip.
- Latency about 0.1 s per frame: a 150 s run at 10 fps is ~150 s per concept, ~25 min for 10 concepts run one after another. **Follow-up for D2: run concepts concurrently** (rate limit is 3,000 RPM; cache and spend already tolerate it).
- A first attempt used `drawbox` with a time expression, which drew nothing; SAM correctly returned zero matches on a blank clip. Check a frame by eye before blaming the model.
