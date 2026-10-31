# g From a Phone: runbook (lite protocol v1)

Spec: `docs/phys-protocol-v1.md` (do not edit once sealed). Filming tips: `docs/phys-filming-guide.md`. Run everything from the repo root. `$ID` is a clip id (P1..P5; pilot P0).

## Before the first real clip
1. `cp docs/phys-data-template.md docs/phys-data.md`, then fill the site line: `latitude (0.1 deg) 40.7, elevation (m) 10`, ball `diameter (mm) 40` (a number follows each label; the scoreboard reads these).
2. Pilot (not a claim): film P0 (a 0.5 m pendulum, 40 s, card in frame), prepare it as in step 4, then:
```bash
BW_UNSEALED=1 uv run python -m bw.phys.run runs/P0/video.mp4 --target "orange ball" --reference "credit card" --length-m L --no-wonder --cap-usd 2 --out-dir runs/P0/measure
uv run python -c "from bw.spend import SpendLog; SpendLog().record('pilot', None, 0, 'PILOT marker: P0 lines above')"
```
   Check the kill criteria in section 6 on `runs/*/measure/overlay.mp4` and `trajectory.json`. Both rows carry `PILOT` in the note column; they are listed but never counted.
3. Seal (the data file is not sealed, the protocol is): `uv run python -m bw.seal --protocol phys`, then `git add docs/phys-protocol.sha256 && git commit -m "seal phys protocol"`. No real run before this commit.

## Each clip
4. Film (tripod, plain wall, card in the motion plane). Strip audio and location, trim in the same step; keep the raw file out of git (`*.mp4` is ignored) and hash it:
```bash
shasum -a 256 raw/$ID.mov
mkdir -p runs/$ID && ffmpeg -i raw/$ID.mov -ss START -to END -an -map_metadata -1 runs/$ID/video.mp4
```
5. Fill the clip's row in `docs/phys-data.md` (tape length pivot to ball top in metres, fps, resolution, distance, trim, raw sha256) and commit it BEFORE running:
```bash
git add docs/phys-data.md && git commit -m "data: $ID row"
```
6. Pendulum: the run length is L = tape + ball radius (the scoreboard fails the clip if `--length-m` differs from it by more than 1 mm):
```bash
python3 -c "print(round(TAPE + DIAMETER_MM / 2000, 4))"
uv run python -m bw.phys.run runs/$ID/video.mp4 --target "orange ball" --reference "credit card" --length-m L --no-wonder --cap-usd 40 --out-dir runs/$ID/measure
```
   A clip that has been run is final; a re-take needs its reason logged in the data file first.
7. Exploratory, P2 and P3 only. Model choice by Wonder (SAM is cached, so this costs one text call):
```bash
uv run python -m bw.phys.run runs/$ID/video.mp4 --target "orange ball" --reference "credit card" --length-m L --cap-usd 40 --out-dir runs/$ID/blind
```
   Scale check, with the ball itself as a no-card scale (add `--length-m L` for a pendulum; its g must not move):
```bash
uv run python -m bw.phys.run runs/$ID/video.mp4 --target "orange ball" --reference "orange ball" --reference-width-mm 40 --no-wonder --cap-usd 40 --out-dir runs/$ID/nocard
```
8. Commit what the protocol says to commit:
```bash
git add spend.jsonl cache/*.txt runs/$ID/sam-input*.mp4 runs/$ID/*/fits.json runs/$ID/*/trajectory.json runs/$ID/*/report.html && git commit -m "run: $ID"
```

## Claim D (P5) order
9. Cut the P5 string, fill its length in the data file, run `uv run python -m bw.phys.scoreboard`. With P1 and P4 done, `runs/phys-scoreboard.md` shows `g_hat` and `T_pred` for P5 (UNVERIFIABLE until it is committed). Type `T_pred` into P5's note (`T_pred (s) committed first: 1.5608`), commit the data file, and only then film P5 and run it as in step 6.

## Glasses clips G1 and G2 (exploratory, Ray-Ban Meta; capture notes in `docs/capture-meta-glasses.md`)
Keep the original with its audio as `raw/$ID.mp4` (the voice notebook reads it); strip only the run copy, then run with card-anchored stabilisation. Fill the data-file row first (G1: head still, G2: head moving), as for any clip.
```bash
ID=G1   # then G2
mkdir -p runs/$ID && ffmpeg -i raw/$ID.mp4 -ss START -to END -an -map_metadata -1 runs/$ID/video.mp4
uv run python -m bw.phys.run runs/$ID/video.mp4 --target "orange ball" --reference "credit card" --length-m L --no-wonder --stabilize-card --cap-usd 40 --out-dir runs/$ID/measure
```
`--stabilize-card` refuses a clip whose card is found in under 70% of frames. The scoreboard lists G1 and G2 in EXPLORATORY with g, its error, SE and the capture fields; no pass or fail.

## Read the scoreboard
```bash
uv run python -m bw.phys.scoreboard
```
It prints the headline and writes `runs/phys-scoreboard.json` and `runs/phys-scoreboard.md`. Read the md top down:
- `DEVIATION` banner: the protocol is unsealed or edited since sealing. Fix or declare it; the report must name it.
- Headline: what passed and failed, always with n. `UNVERIFIABLE` counts as a fail and states the reason (fits.json missing, length mismatch, amplitude A/L over 0.17, fewer than 5 swings, T_pred mismatch). `not tested (n = k, needed n)` means rows or fits are still missing.
- Claim A table: g_i, e_i, SE with the 3 mm length term, expected bias, mean error with the t-interval. Claim D: g_hat, T_pred, T_meas.
- Code commit and tree state: commit before the final scoreboard so `clean` is printed. The `EXPLORATORY` section has no pass or fail.
- Claims A and D are due Nov 2 12:00 noon.
