# Walkaround Witness Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn a phone walkaround of a used car plus the buyer's spoken seller claims into a claim ledger (seller said / panel shows / masked clip), with a pre-registered three-arm ablation and the Oct 29 gate scored by code, not by hand.

**Architecture:** Reuse the Bench Witness toolkit in `bw/` (SAM streaming + cache, Wonder structured judge, spend cap, overlay render). Add a `car` protocol layer: panel concepts for SAM, a Voice Transcribe client that maps spoken claims to frame windows, a Wonder judge variant that scores claims per panel over SAM crops, a ledger writer, and a gate scorer that reads the hashed protocol and prints PASS/FAIL per criterion. Every API response is cached; no API call runs before `docs/protocol.sha256` exists.

**Tech Stack:** Python 3.11, uv, openai SDK against `https://api.meta.ai/v1`, `meta_sam_parser`, ffmpeg/ffprobe, Pillow, pyyaml, pytest. Models: `sam-3.1`, `muse-voice-transcribe-1.0` (file endpoint `POST /v1/asr/transcribe`), `muse-wonder-1.0`.

**Spec:** `/Users/parthsingh/Documents/Omi/AI-Brain-Vault/00 - Inbox/roast-sessions/2026-10-28-meta-rebrainstorm/verdict-v3.md` plus amendments in `verdict-final.md`; protocol template `docs/walkaround-witness-protocol-v1.md`; API notes `docs/meta-api-notes.md`.

## Global Constraints

- No API call before `docs/protocol.sha256` exists and `docs/walkaround-witness-protocol-v1.md` contains no `<<FILL>>` (Task 1 enforces this in `bw/config.py`).
- SAM input is the 10 fps, 1280-wide copy (`bw.sam_events.sam_input`); Wonder and render use the 30 fps original.
- Panel vocabulary, identical in every prompt and every arm: `front bumper, hood, windshield, roof, trunk lid, rear bumper, front-left door, front-right door, rear-left door, rear-right door, front-left fender, front-right fender, rear-left quarter, rear-right quarter, front-left wheel, front-right wheel, rear-left wheel, rear-right wheel`.
- Ledger statuses: `SUPPORTED | CONTRADICTED | UNVERIFIABLE`. `UNVERIFIABLE` is never a false flag.
- Three ablation arms: `whole_video`, `sam_crops`, `voice_frames` (voice-selected frames vs `uniform_frames` at exactly 12 frames per panel).
- Voice: one claim per utterance, at least 1.5 s silence between claims, `keywords` = panel vocabulary, mode `ENDPOINTING`; turn-level timestamps only (no word timestamps exist).
- Spend: `SpendLog` cap stays $90 for the ablation log; the Oct 29 gate must cost under $5 total.
- Privacy before upload: plates, VINs, bystanders masked (Task 5); nothing uploads the 30 fps original with unmasked plates.
- Credits already spent: about $1. Credit terms: see `docs/meta-api-notes.md`.

## Review Focus

1. A walkaround filmed in portrait with a rotation flag: SAM `w/h` is the displayed size, ffprobe reports coded size; boxes must land on the right panel (Task 2 test `test_portrait_rotation_uses_wire_size`).
2. A claim utterance that spans two panels or two claims merged into one turn: the mapper must not silently assign both to one panel (Task 3 test `test_merged_turn_is_flagged_unmapped`).
3. Zero SAM matches for a panel (for example no `hood` visible): the ledger must mark claims about that panel UNVERIFIABLE, never CONTRADICTED (Task 4 test `test_missing_panel_is_unverifiable`).
4. Wonder returns a panel name outside the vocabulary: dropped and logged, not scored (Task 4 test `test_unknown_panel_dropped`).
5. The protocol file edited after sealing: the hash check must refuse to run and name the file (Task 1 test `test_seal_mismatch_refuses`).

---

### Task 1: Protocol seal and the no-call-before-seal guard

**Files:**
- Create: `bw/seal.py`
- Modify: `bw/config.py` (add `require_seal()`; call it inside `client()` and `async_client()`)
- Create: `docs/protocol.sha256` (written by the CLI, not by hand)
- Test: `tests/test_seal.py`

**Interfaces:**
- Produces: `seal(protocol_path: Path, out_path: Path) -> str` (returns the sha256; raises `ValueError("unfilled: <<FILL>> remains at line N")` if any `<<FILL>>` remains); `check_seal(protocol_path, out_path) -> None` (raises `SealError` naming the file when missing or mismatched); CLI `uv run python -m bw.seal docs/walkaround-witness-protocol-v1.md`.
- `bw.config.client()` calls `check_seal(PROTOCOL_PATH, SEAL_PATH)` unless env `BW_UNSEALED=1` (only `scripts/price_probe.py` and tests set it).

- [ ] **Step 1: Write the failing tests**

```python
def test_seal_refuses_unfilled(tmp_path):
    p = tmp_path / "p.md"; p.write_text("name: <<FILL name>>\n")
    with pytest.raises(ValueError, match="unfilled"):
        seal(p, tmp_path / "p.sha256")

def test_seal_roundtrip_and_mismatch(tmp_path):
    p = tmp_path / "p.md"; p.write_text("planter: Alex\n"); out = tmp_path / "p.sha256"
    digest = seal(p, out)
    assert out.read_text().startswith(digest)
    check_seal(p, out)  # no raise
    p.write_text("planter: Alex\nextra\n")
    with pytest.raises(SealError, match="p.md"):
        check_seal(p, out)

def test_client_requires_seal(monkeypatch, tmp_path):
    import bw.config as c
    monkeypatch.setattr(c, "SEAL_PATH", tmp_path / "missing.sha256")
    monkeypatch.delenv("BW_UNSEALED", raising=False)
    with pytest.raises(SealError):
        c.client()
```

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_seal.py -v` Expected: FAIL (no module `bw.seal`).

- [ ] **Step 3: Implement `bw/seal.py` and the `bw/config.py` hook**

`seal` writes `"<sha256>  <protocol basename>  <ISO timestamp>\n"`. `check_seal` recomputes the file hash and compares the first token. `config.PROTOCOL_PATH = repo/docs/walkaround-witness-protocol-v1.md`, `config.SEAL_PATH = repo/docs/protocol.sha256`.

- [ ] **Step 4: Run tests, plus the whole suite**

Run: `uv run pytest -q` Expected: all pass (existing tests that build clients must set `BW_UNSEALED=1` via a `conftest.py` autouse fixture; add `tests/conftest.py` with `monkeypatch.setenv("BW_UNSEALED", "1")`).

- [ ] **Step 5: Commit**

```bash
git add bw/seal.py bw/config.py tests/test_seal.py tests/conftest.py
git commit -m "feat: protocol seal; no API client before the protocol is hashed"
```

### Task 2: Car panel tracking with per-pass box-prompt re-initialisation

**Files:**
- Create: `bw/car_panels.py`
- Modify: `bw/sam_events.py` (export `segment_video`, `tracks_from_result`, `probe`, `sam_input` unchanged; add `CAR_CONCEPTS`)
- Test: `tests/test_car_panels.py`

**Interfaces:**
- Consumes: `segment_video(client, video_path, concept, *, file_id, info, spend, est_usd) -> str`; `tracks_from_result(raw, fps) -> dict[int, list[Box]]`; `Box(frame, t_s, left, top, right, bottom, confidence)`.
- Produces: `PANELS: list[str]` (the Global Constraints vocabulary, in that order); `track_panels(client, video_path, *, spend) -> dict[str, dict[int, Box]]` (panel name -> frame -> Box; one SAM concept request per panel name, raw text cached under `<run>/sam/<panel>.txt`); `panel_stability(tracks, n_frames) -> dict[str, float]` (fraction of frames with a box per panel); `id_swaps(raw_text_by_panel) -> int` (count of frames where a panel concept's object id changes while a box persisted on the previous frame); `write_panels(path, tracks, fps, frame_size)` to `<run>/panels.json` with `{"fps", "frame_size", "panels": {name: [[frame, t_s, l, t, r, b, c], ...]}}`; CLI `uv run python -m bw.car_panels runs/c01/video.mp4`.
- Doors and wheels: when a concept returns several ids on one frame (two doors), keep the largest box per frame and name it by horizontal order within the pass; this is the "per-pass re-initialisation" the spec asks for, implemented as box-prompt follow-up only if the concept prompt returns zero ids for a door in a pass (use `meta_sam_parser.build_object_prompt` with the last known box, `propagation_direction="forward"`).

- [ ] **Step 1: Write the failing tests** (`tests/test_car_panels.py`)

```python
WIRE_L = "<0f>0<|box;x1=10;y1=10;x2=100;y2=200;w=1280;h=720;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n<1f>0<|box;x1=12;y1=10;x2=102;y2=200;w=1280;h=720;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n<2f>3<|box;x1=14;y1=10;x2=104;y2=200;w=1280;h=720;c=0.9|><|mask;x=0;y=0;data=1,1,!!|>\n"

def test_id_swaps_counts_change_with_persisting_box():
    assert id_swaps({"rear-left door": WIRE_L}) == 1

def test_panel_stability_fraction():
    tracks = {"hood": {0: BOX, 1: BOX}, "roof": {}}
    assert panel_stability(tracks, n_frames=4) == {"hood": 0.5, "roof": 0.0}

def test_portrait_rotation_uses_wire_size():
    # wire says w=720;h=1280 (displayed); probe would say 1280x720 (coded)
    raw = WIRE_L.replace("w=1280;h=720", "w=720;h=1280")
    tracks = tracks_from_result(raw, fps=10)
    assert frame_size_from_wire(raw) == (720, 1280)

def test_track_panels_one_request_per_panel_and_cached(tmp_path, monkeypatch):
    calls = []
    fake = FakeSam(lambda concept: calls.append(concept) or WIRE_L)
    monkeypatch.chdir(tmp_path)
    tracks = track_panels(fake, make_video(tmp_path), spend=SpendLog(tmp_path / "s.jsonl"))
    assert set(tracks) == set(PANELS) and len(calls) == len(PANELS)
    track_panels(fake, make_video(tmp_path), spend=SpendLog(tmp_path / "s.jsonl"))
    assert len(calls) == len(PANELS)  # second run served from cache
```

- [ ] **Step 2: Run to verify they fail**

Run: `uv run pytest tests/test_car_panels.py -v` Expected: FAIL (no `bw.car_panels`).

- [ ] **Step 3: Implement `bw/car_panels.py`**

`frame_size_from_wire(raw) -> tuple[int,int] | None` reads the first `w=;h=`. `track_panels` uploads `sam_input(video)` once, reuses `file_id` across panels (same pattern as `sam_events.main`), records SAM spend per request with note `f"{video} {panel}"`. Reuse `FakeSam` shape from `tests/test_pipeline_offline.py`.

- [ ] **Step 4: Run tests** `uv run pytest tests/test_car_panels.py -v` Expected: PASS.

- [ ] **Step 5: Commit** `git commit -am "feat: car panel tracking, stability and id-swap metrics"`

### Task 3: Voice claims: transcribe, split, map to frame windows

**Files:**
- Create: `bw/voice_claims.py`
- Test: `tests/test_voice_claims.py`

**Interfaces:**
- Produces: `extract_audio(video_path) -> Path` (`ffmpeg -vn -ac 1 -ar 16000` to `<run>/audio.wav`); `transcribe(client_http, wav_path, *, keywords=PANELS, spend) -> list[Turn]` where `Turn(turn_id, text, t_start_s, t_end_s)` comes from `POST https://api.meta.ai/v1/asr/transcribe` multipart (`file` part + `request` JSON part `{"mode":"ENDPOINTING","languageBias":["English"],"keywords":[...]}`), non-streamed, parsed from the `turns` array; cached by file hash + keywords; spend recorded at `VOICE_USD_PER_HOUR` x audio seconds; `claims_from_turns(turns) -> list[Claim]` with `Claim(idx, text, panel: str | None, polarity: "ok"|"damage", t_start_s, t_end_s, status: "mapped"|"unmapped")` where `panel` is the first vocabulary term found in the text (word match, hyphen-insensitive) and `status="unmapped"` when zero or two or more panel terms appear; `frame_window(claim, fps, pad_s=2.0) -> tuple[int,int]`; `write_claims(path, claims)` to `<run>/claims.json`; CLI `uv run python -m bw.voice_claims runs/c01/video.mp4`.
- Uses `bw.config.api_key()` for the bearer header with `requests`-free stdlib `urllib` or `httpx` (openai SDK already depends on `httpx`; use `httpx`).

- [ ] **Step 1: Write the failing tests**

```python
TURNS = [Turn(1, "seller says the rear left door was never repainted", 4.0, 7.5),
         Turn(2, "front bumper is original and the rear-right quarter has no rust", 9.0, 13.0),
         Turn(3, "tires are brand new", 15.0, 16.5)]

def test_claims_map_single_panel():
    c = claims_from_turns(TURNS)
    assert c[0].panel == "rear-left door" and c[0].status == "mapped"

def test_merged_turn_is_flagged_unmapped():
    assert claims_from_turns(TURNS)[1].status == "unmapped" and claims_from_turns(TURNS)[1].panel is None

def test_no_panel_term_is_unmapped():
    assert claims_from_turns(TURNS)[2].status == "unmapped"

def test_frame_window_pads_two_seconds():
    assert frame_window(claims_from_turns(TURNS)[0], fps=10) == (20, 95)

def test_transcribe_parses_turns_and_caches(tmp_path, monkeypatch):
    posts = []
    fake = FakeHttp(lambda req: posts.append(req) or {"turns": [{"turnId": 1, "transcript": "hood is fine", "startMs": 1000, "endMs": 2500}]})
    monkeypatch.chdir(tmp_path)
    turns = transcribe(fake, make_wav(tmp_path, seconds=3), spend=SpendLog(tmp_path / "s.jsonl"))
    assert turns == [Turn(1, "hood is fine", 1.0, 2.5)] and posts[0]["request"]["mode"] == "ENDPOINTING"
    transcribe(fake, make_wav(tmp_path, seconds=3), spend=SpendLog(tmp_path / "s.jsonl"))
    assert len(posts) == 1
```

- [ ] **Step 2: Run to verify they fail** `uv run pytest tests/test_voice_claims.py -v` Expected: FAIL.

- [ ] **Step 3: Implement `bw/voice_claims.py`**

Field names of the `turns` array are not in `docs/meta-api-notes.md`: read them from `https://dev.meta.ai/docs/api-reference/voice/transcribe` (or `/docs/api-reference/voice/schemas#turn`) with the wigolo MCP before coding, and record the exact names in a comment. Accept both `startMs/endMs` and `start_ms/end_ms` defensively.

- [ ] **Step 4: Run tests** Expected: PASS. **Step 5: Commit** `git commit -am "feat: voice claims via Muse Voice Transcribe, mapped to panels and frame windows"`

### Task 4: Panel judge (Wonder) with three arms, and the ledger

**Files:**
- Create: `bw/car_judge.py`
- Create: `bw/ledger.py`
- Test: `tests/test_car_judge.py`, `tests/test_ledger.py`

**Interfaces:**
- Consumes: `bw.judge` patterns (`cached`, `cache_key`, `file_sha256`, `SpendLog`, `cost_from_usage`, structured output via `text={"format": {"type": "json_schema", ...}}`); `panels.json` from Task 2; `claims.json` from Task 3; `sam_input` for crops.
- Produces in `bw/car_judge.py`: `CAR_SCHEMA` (object: `findings: [{panel: enum PANELS, condition: enum ["clean","dent","rust","repaint","scratch","tire_wear","unverifiable"], confidence: 0-1, t_s: number|null, evidence: string}]`); `judge_car(client, video_path, *, arm: "whole_video"|"sam_crops"|"voice_frames"|"uniform_frames", panels=None, claims=None, frames_per_panel=12, model="muse-wonder-1.0", effort="medium", spend=None, run_dir=None) -> dict`. `whole_video` uploads the 30 fps mp4 (privacy-masked, Task 5) and asks for all panels; `sam_crops` sends, per panel, up to `frames_per_panel` JPEG crops (expanded box x1.15) sampled uniformly over frames where the panel has a box, as `input_image` data URLs in ONE request per panel; `voice_frames` samples the same count but only inside each claim's `frame_window`; `uniform_frames` samples the same count over the whole clip ignoring claims. Each arm saves `<run>/findings.<arm>.json`, spend note `f"judge {arm} {video_path}"`.
- Produces in `bw/ledger.py`: `build_ledger(claims, findings, panel_tracks_present: set[str]) -> list[Row]` where `Row(claim_idx, text, panel, seller_says: "ok"|"damage", car_shows: condition, status: SUPPORTED|CONTRADICTED|UNVERIFIABLE, confidence, t_s)`. Rules: claim `unmapped` or panel not in `panel_tracks_present` or finding `unverifiable` or finding confidence < 0.6 -> UNVERIFIABLE; seller `ok` + condition `clean` -> SUPPORTED; seller `ok` + damage condition -> CONTRADICTED; seller `damage` + matching damage -> SUPPORTED; seller `damage` + `clean` -> CONTRADICTED. `write_ledger(path, rows)` to `<run>/ledger.<arm>.json` and `ledger.<arm>.md` (table). CLI `uv run python -m bw.ledger runs/c01 --arm sam_crops`.

- [ ] **Step 1: Write the failing tests**

```python
def test_missing_panel_is_unverifiable():
    rows = build_ledger([CLAIM_RL_DOOR_OK], [F("rear-left door", "repaint", 0.9)], panel_tracks_present=set())
    assert rows[0].status == "UNVERIFIABLE"

def test_contradiction_and_support():
    rows = build_ledger([CLAIM_RL_DOOR_OK, CLAIM_HOOD_OK], [F("rear-left door", "repaint", 0.9), F("hood", "clean", 0.8)], {"rear-left door", "hood"})
    assert [r.status for r in rows] == ["CONTRADICTED", "SUPPORTED"]

def test_low_confidence_is_unverifiable():
    rows = build_ledger([CLAIM_HOOD_OK], [F("hood", "dent", 0.4)], {"hood"})
    assert rows[0].status == "UNVERIFIABLE"

def test_unknown_panel_dropped(caplog):
    out = parse_findings('{"findings":[{"panel":"spoiler","condition":"dent","confidence":0.9,"t_s":1,"evidence":"x"}]}')
    assert out == [] and "spoiler" in caplog.text

def test_sam_crops_sends_at_most_12_images_per_panel(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    judge_car(fake, make_video(tmp_path), arm="sam_crops", panels=PANELS_FIXTURE, spend=SpendLog(tmp_path/"s.jsonl"), run_dir=tmp_path)
    assert max(fake.images_per_request) <= 12 and (tmp_path / "findings.sam_crops.json").exists()

def test_voice_frames_only_inside_window(tmp_path, monkeypatch):
    fake = FakeWonder(); monkeypatch.chdir(tmp_path)
    judge_car(fake, make_video(tmp_path), arm="voice_frames", panels=PANELS_FIXTURE, claims=[CLAIM_RL_DOOR_OK], spend=SpendLog(tmp_path/"s.jsonl"), run_dir=tmp_path)
    assert all(20 <= f <= 95 for f in fake.frames_requested["rear-left door"])
```

- [ ] **Step 2: Run to verify they fail.** Expected: FAIL.
- [ ] **Step 3: Implement `bw/car_judge.py` and `bw/ledger.py`.** Crops come from `ffmpeg -ss <t> -frames:v 1` on `sam-input.mp4` into Pillow, cropped with the SAM box scaled by `W/w`; encode JPEG quality 85; data URL. Prompt text states the vocabulary and "report `unverifiable` when the panel is not clearly visible; never guess".
- [ ] **Step 4: Run tests** Expected: PASS. **Step 5: Commit** `git commit -am "feat: Wonder panel judge (4 arms) and claim ledger"`

### Task 5: Privacy masking before upload

**Files:**
- Create: `bw/privacy.py`
- Test: `tests/test_privacy.py`

**Interfaces:**
- Produces: `mask_video(client, video_path, out_path, *, concepts=("license plate", "person", "car")) -> Path`: runs SAM on `sam_input(video)` for each concept, builds per-frame boxes, keeps the LARGEST `car` box per frame as the subject and blurs every other `car` box, every `license plate` box (including the subject's) and every `person` box, by drawing a filled rectangle (black) on the 30 fps frames via the Task 2 frame mapping (`sam_n = round(n / fps * 10)`), and re-encodes with ffmpeg (same pipe pattern as `bw.render.render_overlay`). Output `<run>/video.masked.mp4`. The judge (Task 4) and any upload MUST use the masked file; `judge_car` refuses a path not ending in `.masked.mp4` unless `allow_unmasked=True`.

- [ ] **Step 1: Write the failing tests**

```python
def test_mask_covers_plate_and_bystander(tmp_path):
    out = mask_frames(frames=[solid_frame(64, 48)], boxes={"license plate": {0: [B(0,0,15,7)]}, "car": {0: [B(0,0,63,47), B(40,30,50,40)]}, "person": {}}, fps=10, sam_fps=10)
    assert px(out[0], 2, 2) == (0,0,0) and px(out[0], 45, 35) == (0,0,0) and px(out[0], 30, 20) != (0,0,0)

def test_judge_refuses_unmasked(tmp_path):
    with pytest.raises(ValueError, match="masked"):
        judge_car(FakeWonder(), tmp_path / "video.mp4", arm="whole_video")
```

- [ ] **Step 2-5:** fail, implement, pass, commit `feat: privacy masking before any upload`.

### Task 6: Gate scorer (Oct 29) and kill-test matrix (Oct 30)

**Files:**
- Create: `bw/gate.py`
- Modify: `bw/ablation.py` (add `wilson(k, n) -> tuple[float,float]`; keep existing functions)
- Test: `tests/test_gate.py`

**Interfaces:**
- Consumes: `panels.json`, `claims.json`, `ledger.<arm>.json`, `findings.<arm>.json`, a per-run `truth.yaml` (new; schema below), `docs/walkaround-witness-protocol-v1.md` thresholds (hard-coded constants mirrored from the protocol, with a test that the constants match the protocol text).
- `truth.yaml` per car: `panels: {<panel>: clean|dent|rust|repaint|scratch|tire_wear}` for EVERY panel, `real_defects: [{panel, condition}]`, `planted: [{panel, condition}]`, `claims: [{idx, truth: true|false}]`, `source: {estimator, signed_checklist_path}`.
- Produces: `score_gate(run_dirs, arm="sam_crops") -> dict` with keys `c1_stability (min fraction, swaps)`, `c2_panel_hits (k, n over 5 gate defects)`, `c3_claims (false_caught of 4, false_flags_on_true of 6, glossy_flags)`, `c4_voice (mapped_correct of 10)`, `pass: bool`, `fails: [criterion names]`; thresholds: c1 >= 0.80 for at least 4 panels and swaps == 0; c2 >= 4/5; c3 >= 3/4 caught, <= 1 false flag, glossy <= 1; c4 >= 8/10. `kill_matrix(run_dirs, arms) -> dict`: per arm k/N real defects, false flags per clean panel with denominator, Wilson 95% CI, run agreement across the three cached runs (`judge_car(..., run=1|2|3)` adds `run` to the cache key), planted defects on a separate line; writes `results/kill-test.md` and `.json`. CLI: `uv run python -m bw.gate runs/c01 runs/c02` prints `GATE: PASS` or `GATE: FAIL [c1, c4]`.

- [ ] **Step 1: Write the failing tests** (fixtures under `tmp_path`: two synthetic runs with `truth.yaml`, `panels.json`, `claims.json`, `ledger.sam_crops.json`)

```python
def test_wilson_interval():
    lo, hi = wilson(8, 10); assert 0.48 < lo < 0.50 and 0.93 < hi < 0.95

def test_gate_pass_case(gate_runs_pass):
    g = score_gate(gate_runs_pass); assert g["pass"] and g["fails"] == []

def test_gate_fails_on_id_swap(gate_runs_swap):
    g = score_gate(gate_runs_swap); assert "c1" in g["fails"]

def test_kill_matrix_excludes_planted_and_counts_clean_panels(kill_runs):
    m = kill_matrix(kill_runs, arms=["sam_crops"])
    assert m["sam_crops"]["real"]["n"] == 10 and m["sam_crops"]["planted"]["n"] == 3 and m["sam_crops"]["clean_panels"] >= 30

def test_thresholds_match_protocol_text():
    text = Path("docs/walkaround-witness-protocol-v1.md").read_text()
    assert "at least 4 of 5" in text and "8 of 10" in text and THRESH["c2_min"] == 4 and THRESH["c4_min"] == 8
```

- [ ] **Step 2-5:** fail, implement, pass, commit `feat: Oct 29 gate scorer and Oct 30 kill-test matrix with Wilson CI`.

### Task 7: One command per car, and the hero clip

**Files:**
- Create: `bw/run_car.py`
- Modify: `bw/render.py` (add `render_ledger_clip(video_path, panels_json, ledger_json, out_path, *, panel: str, t_s: float, seconds=4)`: a 4 s masked clip of one panel with the box and the ledger row text as a lower third)
- Test: `tests/test_run_car.py` (offline, fakes for SAM, Voice, Wonder)

**Interfaces:**
- Produces: CLI `uv run python -m bw.run_car runs/c01 [--arms whole_video sam_crops voice_frames uniform_frames] [--runs 3]` which does, in order: `sam_input` -> `mask_video` -> `track_panels` -> `extract_audio` + `transcribe` + `claims_from_turns` -> `judge_car` per arm per run -> `build_ledger` per arm -> `score_gate` if `truth.yaml` exists -> prints spend so far from `SpendLog.total()`; refuses to start if `SpendLog.total() + estimate > 40.0` before the gate has passed (file `results/gate.json` with `pass: true` lifts the cap to 90).

- [ ] **Step 1: failing test** `test_run_car_offline_end_to_end` drives the CLI with fakes and asserts `ledger.sam_crops.md`, `findings.*.json` for all four arms, and `results/gate.json` exist and `spend.jsonl` has one SAM line per panel and one Voice line.
- [ ] **Step 2-5:** fail, implement, pass, commit `feat: run_car pipeline and ledger hero clip`.

### Task 8: Offline dress rehearsal and docs

- [ ] Run `uv run pytest -q` (all tasks); expected all green.
- [ ] Generate a synthetic "car" (ffmpeg `testsrc2` with two colored rectangles standing in for a door and a plate) and run `bw.run_car` with `BW_UNSEALED=1` against fakes to confirm the CLI path; no API call.
- [ ] Update `README.md`: what it is, the four CLIs, the gates, and the exact Oct 29 commands:
  `uv run python -m bw.seal docs/walkaround-witness-protocol-v1.md` then `uv run python -m bw.run_car runs/c01` and `runs/c02`, then `uv run python -m bw.gate runs/c01 runs/c02`.
- [ ] Commit `docs: walkaround witness README and Oct 29 runbook`.

## Self-review notes
- Spec coverage: panel tracking with re-init (T2), Voice mapping and the 1.5 s rule (T3, enforced by the protocol and detected by `unmapped`), four arms and 12 frames (T4), ledger statuses (T4), masking and no unmasked upload (T5), gate criteria 1-4 and the kill matrix with Wilson CI, planted separate, clean-panel denominator, three runs (T6), spend caps $40/$90 (T7), seal before any call (T1), hook/video and releases are people work, not code (not in this plan). Arm naming is consistent: `whole_video`, `sam_crops`, `voice_frames`, `uniform_frames`.
- Review Focus items are pinned to tests in T1, T2, T3, T4 (two), and T5 covers the privacy constraint.
- Open to the implementer: crop expansion factor (1.15 given), JPEG quality, how doors are named by horizontal order, blur vs black fill (black chosen), exact Voice field names (to be read from the API reference, Task 3 step 3).
