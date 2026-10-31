# Glow Check: Nov 1 runbook (solo, at home, nothing to buy)

## Kit (all household)
- **Gloves:** the white **thin disposable** ones (latex, nitrile or vinyl, the kind that peels off inside-out). Cotton or loose plastic food gloves will not work: they cannot be removed glove-in-glove. Purple works too if you find them; use one colour for every run.
- **Tracer:** **highlighter paste**. Pull the felt out of a yellow highlighter (or scribble it hard) into a spoon with a few drops of liquid hand soap and stir. It has to be wet so it transfers, and it washes off. Make a fresh spoonful every 4 runs. **Do not use mustard** unless the pilot rejects the paste: turmeric stains skin and nails and does not wash off between runs.
- **Wear** the dark long-sleeve shirt, sleeves pushed to mid-forearm.
- **Backdrop:** the black towel flat on a table.
- **Photo surface:** one fresh **white paper towel** sheet under your hands for every photo pair (controls too), in the same spot next to the card. Throw it away after each pair, so tracer never carries into the next run.
- **Scale:** a credit card (any 85.6 mm card), lying flat on the backdrop.
- **Phone stand:** a stack of books or a box, so the iPhone looks straight down from about 40 cm.
- Ray-Ban Metas, iPhone, Mac, kitchen sink and soap. A roll of paper towels.
- No tape needed: put your hands in the same spots each time, using the card as a landmark. Small differences are fine because each zone box is drawn generously.

## Setup (once, 20 min)
0. **iPhone:**
   - Settings > Camera > Formats > **Most Compatible** (JPEG, not HEIC). Turn off the 48MP/ProRAW resolution control.
   - Settings > Display & Brightness > Auto-Lock > **Never**.
   - Settings > Camera > Preserve Settings: turn Exposure Adjustment and Night Mode ON, then turn **Night mode off** in the Camera app.

   **Mac:** set the sound output to the Ray-Ban Metas (Bluetooth), run `say test`, and check you hear it in the glasses.
1. Pick one spot with steady light, for example the same lamp or ceiling light, curtains closed so daylight does not change. Lay out the towel, put the card flat on it, and put a paper towel sheet beside the card where your hands go.
2. Put the iPhone on the stand, looking straight down. **Never move it, or the light, again today.** In the Camera app: 1x, flash OFF, long-press to lock exposure (AE/AF lock). Re-lock before every photo pair.
3. **Clean-control photos:** wash your hands, no tracer.
   - Hands flat palm-down on the paper towel beside the card: photo `control_back.jpg`.
   - Palm-up: photo `control_palm.jpg`.
   - AirDrop both to the Mac with Options > **All Photos Data** on. This keeps the EXIF time; a screenshot or a Messages copy loses it, and the run becomes UNVERIFIABLE.
   - If a HEIC arrives anyway: `sips -s format jpeg IMG_1234.HEIC --out runs/D01/uv_back.jpg` (keeps EXIF).
4. I write `protocol/uv_rects.json` from your control photos, then run
   `uv run python -m bw.uv_truth calibrate control_back.jpg control_palm.jpg protocol/uv_rects.json --draw`. Check the PNGs together.

## Pilot (before anything is scored, about $1)
- **P1:**
  1. Gloves on. Dab tracer on the OUTSIDE of both gloves (palms, fingers, backs; a thin layer, about a teaspoon in total).
  2. Glasses on, hands at chest height in front of you. "Hey Meta, take a video." Say "pilot one start".
  3. Remove the gloves the correct way: pinch the outside of one glove at the wrist and peel it off into the other hand, slide a bare finger INSIDE the second glove's cuff, and peel it off over the first.
  4. Say "done". Stop the video.
  5. AirDrop the clip. I run the pipeline. Wait for **NOW take the truth photos**, then take the back and palm photos on a fresh paper towel. Lift your hands straight up, don't slide them.
- **P2:** same, but deliberately bad. Snap the first glove off so the cuff flicks your wrist, and hook your bare thumb under the OUTSIDE of the second glove's cuff.
- After P2: wash with soap, then take a second clean-control pair on a fresh paper towel. It must pass `uv run python -m bw.uv_truth control cb.jpg cp.jpg --after P2 --threshold-mm2 <candidate>` (I run it with the candidate threshold; no yellow left on skin or nails).
- **Go if all of these hold:**
  - Yellow shows on P2 skin in the photos and not on the controls.
  - Every zone where you can see yellow on P2 is reported at or above the threshold by `bw.uv_truth grade` (if not, I tune the colour band and recheck the controls).
  - The post-wash control passes.
  - SAM sees gloves and hands.
  - Wonder names at least one zone on P2 that the photo confirms.
- If not, switch to mustard (or tune the colour band) once, and redo.

## Scored runs D01 to D14 (about 12 min each)
After the pilot I fill the threshold and seed into `docs/glow-protocol-v1.md`, seal it, and print the technique schedule. Each run:
1. Wash and dry your hands. Fresh gloves. Tracer on the outside.
2. Glasses: "Hey Meta, take a video". Say "trial D-zero-one start". Remove the gloves per the schedule (correct / snap / thumb-under-cuff / wrist-brush), hands at chest height. Say "done". Stop.
3. Export from the Meta AI app and AirDrop to the Mac into `raw/`. Tell me, or run the one command I give you.
4. "prediction committed" prints first and the verdict plays in the glasses; the other arms keep running.
   - Wait for the last line, **NOW take the truth photos (back, palm)**. Only then re-lock exposure and take both photos on a fresh paper towel; lift your hands straight up.
   - AirDrop them with All Photos Data.
   - A "warning: secondary arm ... failed" line is fine: that arm scores unverifiable. Never rerun after the photos.
5. Wash with soap until no yellow is left (check your nails and wrists).
   - Take a control photo pair after D04, D08 and D12, then run `uv run python -m bw.uv_truth control cb.jpg cp.jpg --after D04`. A failing or missing control makes the runs since the last good one UNVERIFIABLE.
   - A redone run goes in `runs/retakes.txt` (e.g. `D09b`) and never replaces a D-number.

## Hero take (after D14)
One uncut take, with the iPhone on a tripod or a stack filming you, the laptop screen and a clock:
1. The sealed hash is on screen.
2. You remove the gloves with a snap.
3. The verdict plays.
4. Hold your hands up to the camera: the yellow sits where the glasses said.

Also film one correct removal with no yellow on the skin ("beat the glasses").

## Honest note for the report
The tracer is visible, so the glasses can sometimes see the yellow land on your skin as well as the glove touch. The pitch stays the same: hands-free, first-person, checked against a sealed prediction. A UV tracer (invisible to the camera) is the upgrade if you ever get a 365 nm torch; `bw/uv_truth.py` keeps `UV_PARAMS` for it.

## Privacy
Hands and forearms only in every clip. No mirror, screen, face or mail in frame.
