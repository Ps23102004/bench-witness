# Glow Check: Nov 1 runbook (solo, at home)

## Shopping (about $30, any pharmacy or hardware store)
- Box of **black or purple** nitrile gloves, your size (contrast with skin matters for SAM)
- **365 nm** UV flashlight (not 395 nm if you can choose; 395 leaks purple light that washes the photo)
- Tracer: **Glo Germ** lotion/powder if you find it; otherwise a **yellow highlighter** + unscented white lotion (squeeze highlighter ink into a spoon of lotion, mix)
- Black towel, painter's tape, a dark long-sleeve shirt
- You already have: Ray-Ban Metas, iPhone, a credit card (or any 85.6 mm card), a stand or a stack of books for the phone

## Setup (once, 20 min)
1. Table by a wall, black towel on it. Tape two hand outlines (left, right) on the towel, palm-down. Put the card flat between them.
2. iPhone on a stand straight above the towel, about 40 cm up. Never move it again today. Camera app, 1x, flash OFF, tap to lock exposure (AE/AF lock) with the UV torch on.
3. Room lights off for UV photos. Torch held at the same spot each time (tape a mark on the wall).
4. Clean-control photos: wash hands, no tracer. Hands on the outlines palm-down, UV on, photo `control_back.jpg`. Palm-up, photo `control_palm.jpg`. AirDrop both to the Mac.
5. Write `protocol/uv_rects.json` (zone rectangles in photo pixels; I will do this from your control photos), then run
   `uv run python -m bw.uv_truth calibrate control_back.jpg control_palm.jpg protocol/uv_rects.json --draw` and check the PNGs.

## Pilot (before anything scored, about $1)
- P1: tracer on the OUTSIDE of both gloves (rub a small blob over the palms and fingers of the gloves, let it dry 1 min). Glasses on. Hands at chest height in front of you. "Hey Meta, take a video." Say "pilot one start". Remove gloves the correct way (pinch the outside of one glove at the wrist, peel it off into the other hand, slide a bare finger INSIDE the second glove's cuff, peel it off over the first). Say "done". Stop video.
- AirDrop the clip; I run the pipeline; the prediction is committed; THEN take the two UV photos (back, palm) as in setup.
- P2: same, but deliberately bad: snap the first glove off so the cuff flicks your wrist, and hook your bare thumb under the OUTSIDE of the second glove's cuff.
- Go if: P2 skin glows under UV and controls do not; SAM sees gloves and hands; Wonder names at least one zone on P2 that glows. If not, change glove colour or tracer once and redo.

## Scored runs D01 to D14 (about 12 min each)
After the pilot, I fill the threshold and seed into `docs/glow-protocol-v1.md`, seal it, and print the technique schedule. Each run:
1. Wash and dry hands. Fresh gloves. Tracer on the outside, dry 1 min.
2. Glasses: "Hey Meta, take a video". Say "trial D-zero-one start". Remove gloves per the schedule (correct / snap / thumb-under-cuff / wrist-brush), hands at chest height. Say "done". Stop.
3. Export from the Meta AI app, AirDrop to the Mac into `raw/`. Tell me (or run the one command I give you).
4. Wait for "prediction committed" and the spoken verdict. **Only then** lights off, UV photos back and palm.
5. Wash with soap until nothing glows. Control photo pair after D04, D08, D12.

## Hero take (after D14)
iPhone on a tripod filming you, the laptop screen and a wall clock in one shot, one uncut take: the sealed hash on screen, you remove gloves with a snap, the verdict plays, lights off, UV on, the predicted zones glow. Also: one correct removal where nothing glows ("beat the glasses").

## Privacy
Hands and forearms only in every clip. No mirror, screen, face or mail in frame.
