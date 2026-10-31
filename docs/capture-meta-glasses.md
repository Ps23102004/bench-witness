# Capturing a walkaround with Ray-Ban Meta glasses or the Meta AI app

Any clip where someone talks about things the camera can see works: a used car, an apartment move-in, anything you can write a [scenario pack](../README.md#scenario-packs) for. This page covers getting footage from Meta's glasses or the Meta AI app into a run directory. Phone footage (iPhone, Android) goes through the same command.

Not tested with real glasses footage: `bw.ingest` is tested on synthetic clips (portrait rotation, `.mov`, too short, no video stream). The steps below describe the usual flow; menu names in the Meta AI app change between versions, so follow what your app shows.

## 1. Record

- **Ray-Ban Meta glasses:** start a video with the capture button (or by voice), walk around the subject, and say each claim out loud while the thing it is about is in frame ("the hood has no dents", "the ceiling was repainted last month"). One claim per sentence, at least 1.5 s of silence between claims. The microphones are tuned for the wearer's voice, so if the seller or landlord is the one talking, have the wearer repeat each claim or read it from the listing.
- **Meta AI app (phone camera):** record in the phone's own camera app, or use the Meta AI app's camera if your version has one, with the same rules.
- Keep each clip between 10 s and 10 min. `bw.ingest` refuses anything under 10 s; the Voice API takes at most 10 min of audio (600 s) per clip, so split longer walks.
- Keep the audio on. Without it there are no claims to check; `bw.ingest` still imports a silent clip but warns.
- iPhone: for the best colour, turn HDR video off (Settings, Camera, Record Video). `bw.ingest` converts to 8-bit SDR h264 without tone mapping, so HDR clips can look flat.
- Film the way the pack expects. For `car`, one slow walk around the car; see `docs/walkaround-witness-protocol-v1.md` for the measured protocol. For `apartment`, walk through room by room and linger on each area you talk about.

## 2. Export to the phone or Mac

Glasses footage first syncs to the Meta AI app over Wi-Fi. From the app's gallery, save or share the clip to the phone's camera roll (iPhone Photos, Android Gallery) and then move it to the Mac:

- iPhone to Mac: AirDrop, or Image Capture / Photos, then export the original (a `.mov` or `.mp4`).
- Android to Mac: Android File Transfer or a cloud drive; pick the original, not a compressed share link.

Any `.mp4`, `.mov` or `.m4v` with an h264 or HEVC video stream imports.

## 3. Import

```bash
uv run python -m bw.ingest ~/Downloads/walkaround.mov runs/c01                 # car (the default pack)
uv run python -m bw.ingest ~/Downloads/walkthrough.mp4 runs/apt01 --pack apartment
```

This writes `runs/<x>/video.mp4` (h264 + AAC, rotation applied so a portrait clip is really portrait, even dimensions, faststart) and `runs/<x>/source.json`:

```json
{"original_filename": "walkaround.mov", "sha256": "...", "duration_s": 94.3, "fps": 30.0, "width": 1080, "height": 1920,
 "device": "Apple iPhone 15 Pro", "has_audio": true, "pack": "car", "warnings": []}
```

- `device` is whatever make and model tags the file carries, or `null`. It is a hint, not proof of what filmed the clip.
- All other container metadata, GPS location included, is dropped from `video.mp4` and never copied into `source.json`.
- It also records the pack in `runs/<x>/pack.json`, so later commands pick the same pack. An existing, different `video.mp4` is not replaced unless you pass `--force`.

Then run the pipeline as usual: `uv run python -m bw.run_car runs/c01 --dry-run`, then without `--dry-run`.

## What this does not do

- **No live capture.** Meta's Live AI (the hands-free, always-listening assistant on the glasses) has no third-party API, so nothing here can watch a live stream or answer through the glasses. Walkarounds are recorded, exported and checked afterwards.
- **Live camera access would need the Meta Wearables Device Access Toolkit.** It is a developer toolkit that pairs through the Meta AI app and requires Developer Mode there; Meta's example is [Smart glasses with OpenClaw](https://dev.meta.ai/docs/cookbook/rayban-openclaw), which captures single photos on request, not video. Building an app on it to stream a walkaround into this pipeline is out of scope here.
- **Unmeasured scenarios.** The pre-registered test covers the car scenario only. Packs with `measured: false` (apartment and anything you add) are demos: their outputs carry `"demo": true`, and `bw.gate` refuses them.

## Physics: g From a Phone with Ray-Ban Meta glasses (exploratory clips G1 and G2)

The pendulum protocol (`docs/phys-protocol-v1.md`, section 3) lists two glasses clips next to the tripod ones: **G1**, glasses on a stand or worn with the head held as still as practical; **G2**, worn with small natural head motion. Both are run with `--stabilize-card`. They are exploratory: no pass or fail, a larger error than the tripod clips is expected, and a failure is reported, not hidden.

### Film
- Start the video with "Hey Meta, take a video" (or the capture button). Hang the 0.5 m pendulum against a plain wall and put the credit card in the pendulum's plane, close to the swing, and **keep the whole card in frame for the entire clip**. The card is the ruler and the anchor for every frame; if it leaves the frame for more than 3 frames in a row those frames are dropped, and under 70% of frames the run refuses.
- G1: hold the head as still as practical (or put the glasses on a stand). G2: wear them and let the head drift and sway a little; do not look away.
- Speak the measurements while filming ("string length forty-nine point eight centimetres", "ball diameter forty millimetres", "mass forty-five grams") for the voice notebook. The tape values in `docs/phys-data.md` stay the ground truth.
- Film 40 s or more, so there are at least 5 full swings after trimming. Keep the swing small (A/L under 0.17).

### Export and prepare
Sync to the Meta AI app, save the original to the camera roll, move it to the Mac as in section 2 above, and keep the original as `raw/<id>.mp4` (e.g. `raw/G1.mp4`; `*.mp4` is git-ignored). Hash it and fill the row in the data file as for the tripod clips (`docs/phys-runbook.md`, step 4 and 5).

The run copy is stripped, the raw copy is not. The voice notebook needs the audio, so `raw/<id>.mp4` stays untouched with its sound; only the video the pipeline reads is stripped of audio and metadata:

```bash
mkdir -p runs/$ID && ffmpeg -i raw/$ID.mp4 -ss START -to END -an -map_metadata -1 runs/$ID/video.mp4
```

Do **not** apply `-an -map_metadata -1` to the copy the notebook reads, and never commit `raw/`.

### Run
```bash
uv run python -m bw.phys.run runs/$ID/video.mp4 --target "orange ball" --reference "credit card" --length-m L --no-wonder --stabilize-card --cap-usd 40 --out-dir runs/$ID/measure
```
`fits.json` then carries `context.capture = {mode: "glasses-stabilized", stabilized: true, card_frames_found_pct, max_card_scale_change_pct}`; `trajectory-stabilized.json` holds the card-relative track. The scoreboard shows G1 and G2 next to P1..P4 in its EXPLORATORY section.

### What stabilisation does and does not fix
Each frame, the ball position is (ball centre - card centre) / card width, scaled by the card's true width (85.6 mm, or `--reference-width-mm`). This removes camera **translation and zoom**.
- **Roll is not removed.** Tilting the head rotates the ball-card offset; a large offset plus a time-varying roll leaks into x and y. In the synthetic test (card 0.15 m from the ball, roll +-2 degrees) g stays within 5%; 5 degrees is outside what is tested or promised. Keep the head level and the card close to the ball.
- **Rolling shutter** shears a fast-moving ball against a still card within one frame, so the ball and card are not exactly simultaneous. It is not corrected.
- **The glasses' own stabilisation** may crop and warp the picture, change the zoom over time, and bend straight lines. Zoom is handled (it scales the card too); warps are not. If the app offers a stabilisation or "ultra-wide" toggle, turn it off.
- **Short card dropouts** (up to 3 frames) are interpolated; longer ones are marked missing. The tracker runs on a 10 fps copy, so 3 frames is 0.3 s.
- The overlay video is drawn on the original frames, so with head motion the fitted curve is a card-relative curve and will not sit on the ball; check `report.html` instead.
