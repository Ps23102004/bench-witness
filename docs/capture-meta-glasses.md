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
