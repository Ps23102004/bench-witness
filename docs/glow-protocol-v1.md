# Glow Check (glove doffing): pre-registration protocol v1

Seal rule: no Meta Model API call for a scored run until this file is sealed with `uv run python -m bw.seal --protocol glow` and runs use `BW_PROTOCOL=glow`. The pilot (section 6) is the only exception (`BW_UNSEALED=1`). The `<<FILL>>` markers are filled from the pilot BEFORE sealing; the seal refuses while any remain. File contracts: `docs/glow-contracts.md`. Times are Eastern.

## 1. Who and what grades
- Operator: Parth Singh, alone. Practice setting at home, not a clinical study.
- Ground truth is physical: a visible yellow tracer (`<<FILL tracer: yellow highlighter ink mixed into liquid hand soap (mustard only if the pilot rejects it)>>`) smeared on the OUTSIDE of white disposable gloves; after each removal, two iPhone photos from a fixed stand in fixed room light (backs of hands, palms) on a fresh white paper towel (discarded after each pair, so no tracer carries over) on a dark backdrop with an 85.6 mm card. `bw/uv_truth.py` measures tracer area per zone in mm² (saturated-yellow colour test, file names keep the uv_ prefix). The tracer is visible, so the glasses video may also show transfer; the report says so. Nobody labels truth by hand. Nobody labels truth by hand.
- A zone is contaminated when tracer area >= `<<FILL threshold mm2>>` mm², threshold set in the pilot: at least max(3x the largest false glow on clean controls, 2x the largest zone area on the P1 correct-removal photos, 10 mm²).
- Zones (8): left/right back of hand, palm, thumb, wrist (`packs/doffing.yaml`).

## 2. Ordering (what makes the prediction honest)
For every scored run: the glasses clip is recorded; the pipeline runs; `prediction.json` is written and committed to git (message `predict: D<nn> <arm>`) BEFORE the truth photos are taken. The truth photos' EXIF time must be later than the prediction commit time; a run that breaks this is listed as UNVERIFIABLE (ordering).

## 3. Runs and technique schedule
- n = 14 scored runs, D01 to D14. Technique per run comes from `random.Random(<<FILL seed>>)` choosing among: correct (glove-in-glove / beak method), snap (outer glove snapped off, cuff flicks skin), thumb-under-cuff (bare thumb hooks under the outside of the other glove's cuff), wrist-brush (gloved fingers brush the opposite wrist). The schedule is printed and committed with this file. The operator follows it; the model never sees it.
- Hands stay at chest height in front of the glasses for the whole removal (also correct technique). Dark long sleeves at mid-forearm. No mirror, screen, face or document in frame.
- A clean-control photo pair (no tracer) is taken before D01 and after D04, D08 and D12; if any control zone exceeds the threshold, runs since the last good control are UNVERIFIABLE (drift).

## 4. Claims (pass or fail, fixed now)
Arms (`bw.car_judge`): `contact_crops` (primary: Wonder on SAM glove-to-skin contact crops, one request), `whole_video`, `uniform_frames`, `shuffled_frames`. Prior baseline: `always_wrists` (both wrists contaminated, all else clean).
- A (safety). False-CLEAN = 0: no zone that truth marks contaminated is predicted `clean` by `contact_crops` across all 14 runs. `unverifiable` is never counted as clean.
- B (lift). Zone accuracy of `contact_crops` over 112 zone decisions (unverifiable counts as wrong): the Wilson 95% lower bound is above the `always_wrists` prior accuracy. Also reported: zone F1, run-level bootstrap 95% CI (10,000 resamples, seed `<<FILL seed>>`), and every arm.
- C (it reads motion). `shuffled_frames` F1 is lower than `contact_crops` F1. Reported either way; with a visible tracer it does not isolate motion reading from seeing the stain.
- Visible tracer: the yellow can be seen by the glasses, so B measures detecting visible contact and transfer from first-person video, not inferring invisible contamination. Every headline says "with a visible tracer".
Headline rules: A and B pass: "with a visible tracer, the glasses caught N of M contaminated zones with zero false-clean, beating the textbook prior (n = 14 runs, 112 zones)". Otherwise state exactly what passed and failed with the numbers; never "clinically validated". Every headline ends with its n.

## 5. Rules
- Every filmed run appears on the scoreboard; no exclusions after a result is seen. A re-take is allowed only for a setup failure visible on the raw clip (glasses not recording, hands out of frame, wrong technique vs schedule), logged before the original is run.
- SAM once per run and concept, Wonder once per run and arm; outputs cached and committed with `spend.jsonl`.
- Code changes after the seal are logged as deviations in the scoreboard.
- Privacy: hands and forearms only; audio stripped except the spoken trial ID, which is transcribed and then discarded.

## 6. Pilot and deadlines
- Pilot (never scored), Nov 1 by 10:00: two clean-control photo pairs; P1 correct removal and P2 deliberate snap, each followed by truth photos; run with `BW_UNSEALED=1 --cap-usd 2`. Go criteria, all required: tracer visible on P2 skin in the truth photos and not on controls; `bw.uv_truth grade` on P2 reports at least the threshold for every zone where yellow is visible by eye (else tune the colour band in `protocol/uv_rects.json` "params", recheck the controls, and redo the check); after P2, wash with soap and a second clean-control pair passes `bw.uv_truth control` (no carry-over); SAM finds glove and hand in at least 80% of frames during the removal; Wonder names at least one zone in P2 that the truth photo confirms. If any fail, change tracer (highlighter soap -> mustard) or the colour band once and re-pilot by 11:00. If it fails twice, fall back to Deposit Shield (`00 - Inbox/roast-sessions/2026-10-31-meta-rejudge/`) and say so.
- Budget: about $1 per run (SAM 6 concepts, 4 Wonder arms, one Spark sentence); whole plan under $25; `--cap-usd 40`; never above $135.
- Scored runs done by Nov 1 18:00. Scoreboard by Nov 2 12:00.
