# Glow Check (glove doffing): file contracts between modules

Product: the glasses watch you take gloves off; SAM 3.1 finds glove-to-skin contact moments; Muse Wonder predicts which
skin zones got contaminated; the prediction is hashed and committed BEFORE the truth photo (yellow tracer, room light); code grades the truth photo.
Zones are the `areas` of `packs/doffing.yaml` and are used verbatim everywhere:

    left back of hand, left palm, left thumb, left wrist, right back of hand, right palm, right thumb, right wrist

One run = one glove removal = `runs/D<nn>/`. Files, in pipeline order:

| File | Written by | Shape |
|---|---|---|
| `video.mp4`, `video.masked.mp4` | `bw.ingest`, `bw.privacy` (existing) | glasses clip |
| `sam/<concept>.txt`, `panels.json` | `bw.run_car` / `bw.car_panels` (existing, pack-driven) | SAM wire text; `{"panels": {area: [[frame, t_s, x1, y1, x2, y2, ...]]}, "fps", "frame_size", "n_frames"}` |
| `contact.json` | `bw/contact.py` (new) | `{"fps", "frame_size", "windows": [{"start_f", "end_f", "box": [x1, y1, x2, y2]}], "rows": [[frame, t_s, x1, y1, x2, y2]]}`; `rows` has one row per frame inside any window, box = union of the glove and skin boxes, same coordinate frame as `panels.json`. Empty `windows` is valid (no contact seen). |
| `findings.<arm>.json`, `findings.<arm>.run<N>.json` | `bw.car_judge.judge_car` (existing, +2 arms) | `{"findings": [{"panel": zone, "condition": "contaminated" / "clean" / "unverifiable", "confidence": 0-1, "t_s": number or null, "evidence": str}]}`. Arms: `contact_crops` (ONE request, all zones, crops from `contact.json` rows), `shuffled_frames` (uniform frames in random order, no time labels), plus existing `whole_video`, `uniform_frames`. |
| `prediction.json` | `bw/predict.py` (new) | `{"run", "arm", "zones": {zone: condition}, "findings_sha256", "created_utc", "git_commit"}`; written, `git add`-ed and committed with message `predict: D<nn> <arm>` BEFORE the truth photo exists. A zone missing from findings is `unverifiable`. |
| `verdict.m4a`, `verdict.txt` | `bw/speak.py` (new) | muse-spark one sentence from `prediction.json`, macOS `say -o`. Never says "clean" for an `unverifiable` zone. |
| `uv.jpg` | Parth (iPhone on stand) | two photos, `uv_back.jpg` (backs of hands) and `uv_palm.jpg` (palms), hands on the dark backdrop in the same spots, 85.6 mm card in frame, same stand position every run |
| `uv_template.json` (repo root `protocol/`) | `bw/uv_truth.py calibrate` (new), once, from the clean-control photos | `{"back": {zone: [x1, y1, x2, y2]}, "palm": {...}, "card": [x1, y1, x2, y2], "image_size": [w, h]}` in pixel coords of the stand photo |
| `truth.json` | `bw/uv_truth.py` (new) | `{"zones": {zone: {"glow_mm2": float, "glow_frac": float, "contaminated": bool}}, "threshold": {...}, "control_sha256": str, "mm_per_px": float, "photos_sha256": {...}}`. `contaminated` = glow_mm2 >= the sealed threshold in `docs/glow-protocol-v1.md`. |
| `card.png` | `bw/predict.py` | hand map, predicted zones lit, hash, UTC time, git commit, provenance footer (reuse `bw/phys/report.footer_html` idea; a PNG via Pillow is enough) |
| `results/glow-scoreboard.md`, `.json` | `bw/zone_gate.py` (new) | per arm: zone F1, accuracy with Wilson CI (`bw.ablation.wilson`), false-CLEAN count (truth contaminated, predicted clean), run-level bootstrap CI of F1, and the `always_wrists` prior (both wrists contaminated, all else clean) scored the same way; kill line: PASS when the contact_crops accuracy CI lower bound > prior accuracy and false-CLEAN == 0 |

Rules every module keeps: fail closed (missing or unparseable input -> `unverifiable` / CAN'T TELL, never `clean`);
no API client before `docs/glow-protocol-v1.md` is sealed (`BW_PROTOCOL=glow`); nothing in truth is typed by hand except
the template rectangles and the tape measurements, both committed before any scored run.
