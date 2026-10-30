# g From a Phone: pre-registration protocol v1

Seal rule: no Meta Model API call is made until this file is sealed with `uv run python -m bw.seal --protocol phys` (writes its sha256 and a timestamp to `docs/phys-protocol.sha256`) and runs use `BW_PROTOCOL=phys`. The only exception is the pilot in section 2, item 9. Everything in this file is fixed at sealing. Measured values (lengths, masses, frame rates, times, trims, hashes, site) go in `docs/phys-data.md`, a copy of `docs/phys-data-template.md`, which is not sealed. This file has no blanks. Dates and times are Pacific. Template for rigor: `docs/walkaround-witness-protocol-v1.md`.

## 1. Roles
- Operator: Parth Singh, alone. He films, measures, runs the pipeline and writes the data file. No other person is needed for any claim. P5 is filmed on the tripod with the phone's timer.
- Grader: code, not a person. `bw/phys/scoreboard.py` computes every pass or fail from `docs/phys-data.md`, `spend.jsonl` and the `runs/<id>/<arm>/fits.json` files committed to git. Nobody marks their own work by hand. The inputs it grades (lengths, masses, trims) are typed by the operator; section 6 forces them into git before any result exists. Ordering is self-attested through local git and `spend.jsonl` timestamps. It guards against accidental edits, not a dishonest operator.
- Ground truth is physical: pendulum length L = pivot to top of ball (tape, nearest mm) + ball radius (half the measured diameter), with sigma_L = 3 mm; masses on a kitchen scale (nearest g); the printed card width (85.6 mm); and local gravity.
- g_ref = WGS84 Somigliana gravity at the filming latitude phi, 9.7803253359 x (1 + 0.00193185265241 sin^2 phi) / sqrt(1 - 0.00669437999013 sin^2 phi), minus 3.086e-6 x elevation (m). Latitude (0.1 deg) and elevation (10 m) are in the data file. Every percent error is against g_ref.

## 2. Before sealing (all must be done; items 1 to 7 each with a passing synthetic test)
1. Wonder run number: `choose_model` takes a run number 1, 2 or 3 that is part of the cache key, and `bw/phys/run.py --wonder-run N` passes it, so three runs are three real calls.
2. Short clips: for clips under 3 s, `sam_input` keeps the capture rate (`-r` equal to the ffprobe rate, at most 120) instead of 10 fps, and t = frame / that rate.
3. `bw/phys/scoreboard.py` exists and computes every claim and check below from the data file, `spend.jsonl` and the fits.json files; a synthetic test covers each pass, fail and UNVERIFIABLE line, the arm paths and the `choice.source` rule.
4. Blind mode for claim B: runs without `--length-m` and `--mass-kg`, so Wonder is not told which system it is looking at.
5. `run.py --cap-usd X` is passed to `SpendLog(cap_usd=X)`. One line is appended to `spend.jsonl` for the $0.93 day-1 probe (`"note": "day-1 probe, from probe-results"`), so the ledger matches the credits page.
6. `fit.py`: the pendulum-without-length value is renamed `L_if_g_std` (it uses `G_STD`).
7. `.gitignore`: `cache/` becomes `cache/*` plus `!cache/*.txt`, and `!runs/[PFS][0-9]*/sam-input*.mp4` is added, so every SAM and Wonder answer and the exact copy SAM saw are committed. `tests/phys/test_phys_preseal.py` checks items 1 to 6 and that these paths are not ignored (`git check-ignore`). The seal is valid only with it green.
8. This file is committed before the pilot. Any change between that commit and the seal commit is shown as a git diff in the report.
9. Pilot (not a claim clip, never in any k/n), by Oct 31 23:59: P0, a 0.5 m pendulum clip (40 s), and F0, a drop with the card, both filmed as in section 3 and run with `BW_UNSEALED=1 --no-wonder --cap-usd 2`, each logged in `spend.jsonl` with note `PILOT`. Kill criteria, all required: the ball is tracked in >= 90% of SAM frames; on `overlay.mp4` the box centre is within 1 ball radius of the ball in 10 frames checked by eye; the card is found in >= 90% of frames with `scale_rel_unc` <= 3%; F0 gives >= 30 samples. Results go in the data file. If any fail, change the backdrop, phrase or frame rate once and re-pilot by Nov 1 10:00. If the card fails twice, all clips use the no-card video FOV scale (5E), claim E and drop g are dropped, and the report says so. If the ball fails twice, no claims are made and the report shows the pilot.
10. Code freeze: the seal commit (the one that adds `docs/phys-protocol.sha256`) contains, with no uncommitted changes, `bw/phys/run.py`, `fit.py`, `judge.py` (so `INSTRUCTIONS` and `SCHEMA`), `track.py` (so `MIN_SAMPLES` and gap filling), `calibrate.py`, `scoreboard.py` and `bw/sam_events.py`. `scoreboard.py` writes each file's sha256 and `code_matches_seal` (`git diff --quiet <seal commit> -- <files>`). If false, `runs/phys-scoreboard.json` and the report carry a DEVIATION banner, the change is logged, and every clip is re-run.

## 3. Equipment and filming (fixed)
- One ball for every clip (target phrase "orange ball"): solid rubber or similar, >= 40 g, diameter recorded. The same phrase in every run, so the phrase gives no hint.
- Scale card: a credit card (85.6 mm) taped to a thin stiff stand or rod placed in the plane of the motion, outside the ball's path. If it must be on the wall, the wall-to-motion-plane offset d and camera-to-wall distance D are recorded and the scoreboard multiplies m per px by (D - d) / D.
- Tripod or a solidly propped phone, square to the plane of motion, 1 to 2 m away. Frame rate, ffprobe `avg_frame_rate` and `r_frame_rate`, orientation, resolution and camera distance are recorded per clip. A clip whose two rates differ by more than 1% is UNVERIFIABLE (rate).
- Pendulum: string clamped between two flat surfaces at the pivot (not looped over a hook), amplitude <= 10 degrees (A/L <= 0.17), at least 5 full swings, landscape.
- Spring (S1, S2): S1 = the ball alone; S2 = the same ball plus weighed washers taped above it, ball fully visible. Unloaded and loaded lengths are measured with the spring hanging, and the S2 loaded length exceeds S1's by >= 0.08 m. Start each oscillation with amplitude at most half of S1's extension beyond the unloaded length, so the spring never goes slack. At least 5 full cycles.
- Drops (F1, F2): 120 fps if the phone offers it at the true rate (not slow-motion playback), else 60 fps; portrait, so the sensor readout runs across the fall, not along it (rolling-shutter bias on g then under 0.5%); drop height 1.5 to 2.0 m with the whole fall in frame. The frame budget (fall time x fps) is recorded.
- Order of video handling: record the raw file's sha256 and ffprobe `creation_time`; clean (section 9); trim with re-encode so the cut is frame-accurate: `ffmpeg -ss <start> -to <end> -i video.clean.mp4 -c:v libx264 -crf 18 -an video.mp4`; record the sha256 of `video.mp4`. Trims start at least 1 s after release (swings, springs) or at the first frame where the ball is fully clear of the hand (drops), and end before the object is touched or hits the floor. Trim times are chosen from the raw video before any pipeline run.

## 4. Clips and runs
- Every clip lives in `runs/<id>/video.mp4`. Every run uses `--out-dir runs/<id>/<arm>`, arm one of `measure`, `blind-r1`, `blind-r2`, `blind-r3`. The scoreboard reads only those paths.
- P1 to P4: pendulum at about 0.30, 0.50, 0.75 and 1.00 m. Measurement arm: `--length-m L --reference "credit card" --no-wonder --cap-usd C`.
- If the card is not detected in a P clip, its measurement arm is re-run with `--scale-mm-per-px` set to the video-FOV no-card scale of 5E (the ball track is cached; no new call). g counts for claims A and D; the clip is unverifiable only for E and for A in metres. For F and S clips "card not found" stays UNVERIFIABLE.
- F1, F2: drops as in section 3. Measurement arm: `--reference "credit card" --no-wonder --cap-usd C`.
- S1, S2: measurement arm: `--mass-kg m_eff --reference "credit card" --no-wonder --cap-usd C`, where m_eff = hanging mass + one third of the spring's own mass (both weighed).
- P5: held-out pendulum at about 0.60 m, filmed only after the claim D prediction is committed.
- Blind arms for claim B: P2, P3, F1, F2, S1, S2, each with `--reference "credit card" --wonder-run N` only (no length, no mass), N = 1, 2, 3 (`muse-wonder-1.0`, effort low). The SAM output is cached, so a blind run costs only the Wonder call.
- C is 40 until the scoreboard shows claim A passed, then 90 (section 7).

## 5. Claims, thresholds and computations (sealed)
All clips share one phone, string, spring, room and operator, so every interval describes repeatability of this setup, not accuracy for other phones. Means and intervals use verifiable clips only and are labelled with their n.

A. g from a pendulum. n = 4 (P1 to P4).
- g_i is `g` in the `damped_pendulum` row of `runs/P<i>/measure/fits.json` (L x ((2 pi / T)^2 + gamma^2)). If its `context.length_m` differs from the data-file L by more than 1 mm, the clip is UNVERIFIABLE (input mismatch). e_i = (g_i - g_ref) / g_ref.
- Pass: |e_i| <= 2% for all 4 clips.
- Reported: each e_i with combined SE = g_i x sqrt((se_fit / g_i)^2 + (sigma_L / L)^2); the mean signed error with a t-interval, mean +/- t(0.975, n - 1) x s / sqrt(n) (3.182 for n = 4; assumes roughly normal errors); a Wilson 95% interval on k/4.
- Error budget line per clip, reported, not corrected: expected bias -(theta^2 / 8 + 2 r^2 / (5 L^2)), theta = A / L from the fit, r = ball radius. A / L over 0.18 is a caveat on the row; over 0.26 (15 degrees) the clip is UNVERIFIABLE (amplitude).

B. Model choice. n = 6 blind clips (P2, P3 true model `damped_pendulum`; F1, F2 `free_fall`; S1, S2 `damped_spring`).
- What B tests: that Wonder does no worse than the deterministic lowest-AIC baseline on easy cases. `damped_pendulum` and `damped_spring` fit identically and differ only by `prior`, the prompt names the axis rule, and fps and duration reveal a drop, so lowest AIC is expected to score 6 of 6. B does not show that Wonder adds a capability.
- A blind run counts for Wonder only if its `choice.source == "wonder"`; any other source, including the ChoiceRejected fallback to lowest AIC, is a wrong answer. Wonder's answer per clip is the majority of its 3 runs; three different answers is a wrong answer.
- Pass: Wonder majority correct on >= 5 of 6 clips AND Wonder's score >= the lowest-AIC score.
- Reported: k/6 with a Wilson 95% interval, the lowest-AIC score out of 6, run agreement rate (clips where all 3 runs agree), and agreement between Wonder's majority and lowest AIC.

C. Spring constant, an unknown measured two ways. n = 2 (S1, S2).
- Static: k_static = (m2 - m1) g_ref / (x2 - x1), from the hanging masses and loaded rest lengths of S1 and S2 (the two-point slope removes the coil preload).
- Dynamic: k_fit is `k` in the `damped_spring` row of each measurement arm. If the fit amplitude exceeds half of S1's extension beyond the unloaded length, the clip is UNVERIFIABLE (slack).
- Pass: both k_fit within 10% of k_static. Two values reported, no interval.

D. Held-out prediction. n = 1 (P5).
- g_hat = mean of g from P1 and P4. T_pred = `predict_pendulum_period(L5, g_hat)`, L5 = P5's length in the data-file clip table, measured before filming.
- T_pred is committed to git before P5 is filmed. The scoreboard recomputes g_hat and T_pred from the fits.json files and L5, marks D UNVERIFIABLE if the committed T_pred differs by more than 0.1% or its commit is later than P5's raw `creation_time`, and is "not tested" if P1 or P4 has no g.
- T_meas is `T` in the `damped_pendulum` row of P5. Pass: |T_meas - T_pred| / T_pred <= 1%.

E. Does the scale card matter (honesty arm, no threshold). Clips F1, F2, P1 to P4.
- No-card scale, as a user without a card would guess it: m per px = 2 x 1.5 m x tan(FOV / 2) / 1280 (the SAM copy's width; cx, cy are SAM-frame pixels), at the guide's nominal 1.5 m. Two FOVs, both reported: the video-mode FOV, measured once from a still of a separate calibration clip of a 1 m tape at a measured distance (by eye, no API call), and the phone's published photo FOV.
- Report drop g with the card scale and both no-card scales, against g_ref.
- Pendulum g with a tape length does not depend on the scale, so P1 to P4 must give the same g every way. Any difference is a bug and is reported as one.

## 6. Rules
- Every filmed clip appears in the scoreboard. No exclusions after a result is seen.
- Before any pipeline run of a clip, its data row (length, masses, spring lengths, trims, raw sha256, raw `creation_time`) is in a git commit. The scoreboard checks via `git log --format=%cI -- docs/phys-data.md` that this commit is earlier than the first `spend.jsonl` entry naming `runs/<id>/`, and marks the clip UNVERIFIABLE (order) otherwise.
- At the end of each filming session, a manifest of every video file on the phone from that session (filename, `creation_time`, duration) is committed. The scoreboard requires a clip row, a RE-TAKEN line or a "not a clip: reason" line for each one.
- Re-takes: allowed only for a setup failure visible on the raw video (camera moved, object left the frame, object hit something, card missing or off-plane, light changed, recording stopped early), never for a number that looks wrong. A re-take logged in the failure log before the original is ever run replaces the original in every claim (P1b counts as P1); the original is listed as RE-TAKEN: reason, is not run, and is not in any k/n. A clip that has been run is final: if it is unverifiable it counts as a fail and cannot be re-taken.
- SAM runs once per clip and concept; Wonder once per clip and run number. All raw outputs are cached and committed. Reruns read the cache.
- Committed: `spend.jsonl`, `cache/*.txt`, `runs/<id>/sam-input*.mp4` (exactly what SAM saw, a few MB each), every fits.json and the data file. Full-resolution clips are kept locally, with raw and cleaned sha256 in the data file.
- `bw/phys/scoreboard.py` writes `runs/phys-scoreboard.json` from committed files only. The report quotes the scoreboard, never a hand-copied number.

## 7. Budget (credits $150; $0.93 spent in the day-1 probe)
- Estimate per clip: SAM bills every frame at $0.0002 (`bw/pricing.py`). A 40 s clip at 10 fps, two concepts (ball and card) = 800 frames = $0.16; a 3 s drop at 120 fps = 720 frames = $0.14. Wonder on the fit table is text only: about $0.02 to $0.04 per call, estimated from the `bw/pricing.py` token prices for about 3k input and 1k output tokens (not yet measured); the first real call's cost replaces this estimate. Budget $0.10 per call, so $0.30 per blind clip.
- Whole plan (pilot, 9 clips, 6 blind clips, re-takes): under $10. The caps are for safety, not expected spend.
- Caps are on the whole `spend.jsonl` total, which also holds earlier car-project spend ($0.05) and the day-1 probe line ($0.93). Runs use `--cap-usd 40` until the scoreboard shows claim A passed, then `--cap-usd 90`. $15 reserve untouched. $30 for the demo. Never above $135.

## 8. Deadlines and what failure means
- Pilot: Oct 31 23:59; re-pilot Nov 1 10:00 (section 2, item 9). Claim A: Nov 2, 12:00 noon.
- 4 of 4 within 2%: the headline may say "g recovered within 2% (n = 4 clips)".
- 3 of 4: the headline says "3 of 4 clips within 2%", with the mean error and its t-interval.
- Fewer than 3 of 4, or claim A not finished by the deadline: the headline is the measured mean error with its t-interval and n. No "accurate" or "within 2%" wording anywhere.
- Every headline ends with its n ("(n = 4 clips)" or "(k of n clips)").
- Any claim that fails is reported as failed, with its numbers, on the same page as the claims that pass. A claim with fewer clips than its n is "not tested (n = k, needed n)", never pass or fail.
- A change to this file after sealing breaks the API guard. A v2 is a new file with its own seal, and the report names both versions.

## 9. Privacy
- No people or faces in frame during the trimmed part; hands only before release. No screens, mail, or papers with text in view. Plain wall or sheet behind the motion.
- Raw clips are cleaned after their sha256 and `creation_time` are recorded: `ffmpeg -i raw.mp4 -an -map_metadata -1 -c:v copy video.clean.mp4` (no audio, no location data), then trimmed as in section 3.
- SAM receives only the silent `sam-input` copy (10 fps, or the capture rate for drops). Wonder receives only the fit table, never the video.

## 10. Unverifiable, and how the report says it
A clip is unverifiable when its result cannot be checked: the tracker refuses it (fewer than 30 samples), the card is not found (F and S clips; P clips see section 4), the fit does not converge, fewer than 3 full swings or cycles are tracked, a required measurement is missing, the rate, order, input-mismatch, amplitude or slack check fails, or Wonder's answer is rejected (a wrong answer in B).
- The scoreboard row says "UNVERIFIABLE: reason" in place of a number.
- It counts as a fail in every k/n and is never dropped from the denominator. It is left out of means and intervals, which state their n.
- The report lists unverifiable clips in the same table as the rest, with the reason and the raw-video timestamp that shows it.
