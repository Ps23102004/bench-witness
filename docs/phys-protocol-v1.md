# g From a Phone: pre-registration protocol v1 (lite)

Seal rule: no Meta Model API call is made until this file is sealed with `uv run python -m bw.seal --protocol phys` (sha256 and timestamp go to `docs/phys-protocol.sha256`) and runs use `BW_PROTOCOL=phys`. The one exception is the pilot (section 6). This file has no blanks. Measured values (lengths, masses, frame rates, latitude, trims) go in `docs/phys-data.md`, copied from `docs/phys-data-template.md`, which is not sealed. A longer draft with extra checks is kept in `docs/archive/` and is NOT part of this test. Dates and times are Eastern.

## 1. Who and what grades
- Operator: Parth Singh, alone. Nobody else is needed for any claim.
- Grader: code. `bw/phys/scoreboard.py` computes every pass or fail below from `docs/phys-data.md` and the `fits.json` files in git. The operator does not mark anything by hand. The inputs it grades (lengths, trims) are typed by the operator and committed before the run (section 4), so this guards against accidental changes, not a dishonest operator.
- Ground truth is physical: pendulum length L = pivot to top of ball (tape, nearest mm) plus the ball radius, with an uncertainty of 3 mm; ball diameter by ruler; the printed credit-card width 85.6 mm; local gravity g_ref from the Somigliana formula at the filming latitude (0.1 deg) and elevation (10 m) in the data file: g_ref = 9.7803253359 (1 + 0.00193185265241 sin^2 phi) / sqrt(1 - 0.00669437999013 sin^2 phi) - 3.086e-6 x elevation.

## 2. The two claims (pass or fail, fixed now)
A. Pendulum g. n = 4 clips (P1 to P4) at about 0.30, 0.50, 0.75 and 1.00 m, same ball and string.
- g_i is the `g` in the `damped_pendulum` row of `runs/P<i>/measure/fits.json`, computed as L x ((2 pi / T)^2 + gamma^2) with the tape L. e_i = (g_i - g_ref) / g_ref.
- Pass: |e_i| <= 3% for all 4 clips. Reported either way: every e_i, the mean signed error with a t-interval (3.182 x s / sqrt(4)), and the expected small-angle and ball-size bias per clip, -(theta^2 / 8 + 2 r^2 / (5 L^2)), as information, not a correction.
- Amplitude at most 10 degrees (A / L <= 0.17), at least 5 full swings. A clip outside that is UNVERIFIABLE (amplitude).

D. Held-out prediction. n = 1 clip (P5), a pendulum of about 0.60 m filmed AFTER the prediction is committed.
- g_hat = mean of g from P1 and P4. T_pred = `predict_pendulum_period(L5, g_hat)` with the measured L5. The number T_pred is committed to git before P5 is filmed.
- T_meas is `T` in the `damped_pendulum` row of P5. Pass: |T_meas - T_pred| / T_pred <= 2%.

Headline rules: 4 of 4 and D pass: "g recovered within 3% on 4 clips; held-out period predicted within 2% (n = 4 and 1)". Otherwise state exactly what passed and what failed with the numbers, and never use "accurate". Every headline ends with its n. A claim with fewer clips than its n is "not tested (n = k, needed n)". A clip that cannot be checked is UNVERIFIABLE with its reason, counts as a fail in k/n and is listed in the same table.

## 3. Exploratory results (reported, no pass or fail, not pre-registered claims)
- Model choice: Wonder blind vs the lowest-AIC baseline on P2 and P3 (both true pendulums): what each chose, whether they agree. This cannot show that Wonder adds a capability on easy cases, and the report says so.
- Does the scale card matter: re-run the pendulum clips with the ball itself as the scale reference. Pendulum g with a tape length does not depend on scale; any difference is reported as a bug.
- Drops are not part of this test: SAM runs on a 10 fps copy, which gives too few samples for a 0.6 s fall. A drop clip is shown in the demo only if the pipeline later supports a capture-rate copy, and then as a demo, not a result.
- Glasses-worn capture (Ray-Ban Meta): G1, the 0.5 m pendulum filmed with the glasses on a stand or worn with the head held still; G2, filmed worn with natural small head motion. Both are run with card-anchored stabilisation (`--stabilize-card`: each frame is measured relative to the card's position and size, which removes camera translation and zoom but not roll). Report g and its error against g_ref for G1 and G2 next to the tripod clips. Larger error is expected and the report says so; a failure is reported, never hidden.
- Voice notebook: the spoken measurements on the glasses audio (string length, ball diameter, mass) are transcribed with Muse Voice Transcribe and extracted into numbers, then compared with the tape values typed in the data file. Report the agreement per field. The data file always holds the tape values; speech is never used as ground truth.
- Cost per clip from `spend.jsonl`, and any cached tokens the API reports.
These are labelled EXPLORATORY wherever they appear.

## 4. Rules
- One ball, target phrase "orange ball", and the card as the reference, in every clip. Tripod or solid prop, phone square to the motion, 1 to 2 m away, plain wall behind. Frame rate, resolution and camera distance are recorded per clip.
- Every filmed clip appears in the scoreboard; no exclusions after a result is seen. A clip may be re-filmed only for a setup failure visible on the raw video (camera moved, ball left the frame, card missing, recording stopped), logged before the original is run; the original is then listed as RE-TAKEN with the reason. A clip that has been run is final.
- The data row for a clip (length, mass if any, trims, frame rate) is committed to git before that clip is run. Trims are chosen from the raw video before any run.
- SAM runs once per clip and concept, Wonder once per clip; outputs are cached and committed (`spend.jsonl`, `cache/*.txt`, every `fits.json`). Runs write to `runs/<id>/measure` (and `blind` for the exploratory model choice) so one never overwrites another.
- The scoreboard records the git commit of the code at the time of each run and whether the working tree was dirty; the report says so. Code changes after the seal are logged as deviations.
- Privacy: no faces, no screens or papers in frame; raw clips are stripped of audio and location with `ffmpeg -an -map_metadata -1` before use.

## 5. Budget (credits $150; spent so far about $1)
SAM bills every frame at $0.0002: a 40 s clip at 10 fps with two concepts is about $0.16. Whole plan under $5. Runs use `--cap-usd 40`; $15 reserve untouched; $30 held for the demo; never above $135.

## 6. Pilot and deadlines
- Pilot (not a claim, never in any k/n), by Oct 31 23:59: P0, a 0.5 m pendulum (40 s) with the card in frame, run with `BW_UNSEALED=1 --no-wonder --cap-usd 2`, noted PILOT in `spend.jsonl`. Kill criteria, all required: the ball is tracked in at least 90% of SAM frames; the box centre sits within one ball radius of the ball in 10 frames checked on `overlay.mp4`; the card is found in at least 90% of frames with scale uncertainty at most 3%. If any fail, change backdrop, phrase or lighting once and re-pilot by Nov 1 10:00. If the card fails twice, drop the card-dependent exploratory results and say so (pendulum g with a tape length does not use the card). If the ball fails twice, no claims are made and the report shows the pilot.
- Claim A and D finished by Nov 2 12:00 noon. A change to this file after sealing breaks the API guard; a v2 is a new file with its own seal, and the report names both.
