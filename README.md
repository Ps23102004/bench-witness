# Walkaround Witness (bench-witness)

Turns a phone walkaround of a used car plus the buyer's spoken seller claims into a claim ledger: what the seller said, what the panel shows, and a masked clip as evidence. Built on Meta's Model API: SAM 3.1 (panel tracking), Muse Voice Transcribe (claims to frame windows), Muse Wonder (structured judge). Python 3.11, run everything with `uv run`.

Every API response is cached and every call is logged to the spend log. Nothing calls the API before the protocol is sealed.

## Pipeline and CLIs

Each run lives in a directory like `runs/c01/` holding `video.mp4`.

| Command | Reads | Writes |
|---|---|---|
| `uv run python -m bw.seal docs/walkaround-witness-protocol-v1.md` | the protocol (refuses if any `<<FILL>>` remains) | `docs/protocol.sha256` |
| `uv run python -m bw.privacy runs/c01/video.mp4` | video | `video.masked.mp4` (plates, bystanders, other cars blacked out) |
| `uv run python -m bw.car_panels runs/c01/video.mp4` | video, optional `passes.yaml` | `panels.json` (with `n_frames`), `sam/<concept>.txt` for the 9 generic concepts and `sam/reinit-<panel>-<pass>.txt` (raw SAM, cached) |
| `uv run python -m bw.voice_claims runs/c01/video.mp4` | video audio | `audio.wav`, `claims.json` |
| `uv run python -m bw.car_judge runs/c01 --arm sam_crops [--run N]` | masked video, `panels.json`, `claims.json` | `findings.<arm>.json` |
| `uv run python -m bw.ledger runs/c01 --arm sam_crops` | claims, findings, panels | `ledger.<arm>.json`, `ledger.<arm>.md` |
| `uv run python -m bw.run_car runs/c01 [--arms ...] [--runs 3] [--dry-run]` | all of the above, in order | everything above, `findings.<arm>.run<N>.json`, `hero.mp4`; with `truth.yaml` a one-car `<run>/gate.json` (and `results/gate.json` only while no passing gate exists) |
| `uv run python -m bw.gate runs/c01 runs/c02 [--arm A] [--kill ARM ...]` | `truth.yaml`, panels, claims, ledgers, findings | prints `GATE: PASS` or `GATE: FAIL [...]`; `--kill` writes `results/kill-test.md` and `.json` |

Ledger statuses: `SUPPORTED`, `CONTRADICTED`, `UNVERIFIABLE`. `UNVERIFIABLE` is never a false flag (unmapped claim, panel not tracked, low confidence, or Wonder said it could not see it).

SAM concepts run concurrently (`track_panels(..., max_workers=6)` and `mask_video(..., max_workers=6)`): one upload per video, deleted once; cache keys and spend records are as before. If one concept fails the others finish and stay cached, then the first error is raised.

Side panels are named by walkaround pass, not by position in the frame. A pass ends after more than 2 s with no panel box. `runs/<car>/passes.yaml` says which side each pass films and which way you walked (default shown; `direction: clockwise` alone gives `[front, passenger-side, rear, driver-side]`):

```yaml
order: [front, driver-side, rear, passenger-side]
direction: counterclockwise
```

In a side pass, doors, wheels, fenders and quarters are named in the order they first appear over time: walking counterclockwise you meet the driver side front to rear (first door = front-left) and the passenger side rear to front (first door = rear-right). Bumpers are named only in the front and rear passes; hood, roof, windshield and trunk lid in any pass. Passes beyond the listed order name no side panels. Driver side is taken to be the car's left.

Gate criterion 1 counts an ID swap on a multi-object concept (door, wheel, bumper, fender, quarter panel) only when, one frame step apart, an id vanishes and a new id appears with box IoU above 0.5. One object leaving while another enters is not a swap. Single-object concepts keep the strict rule.

Ablation arms: `whole_video` (masked 30 fps clip), `sam_crops` (up to 12 SAM crops per panel), `voice_frames` (12 frames per panel inside each claim's window, plus or minus 2 s), `uniform_frames` (same 12-frame budget over the whole clip). The panel vocabulary is identical in every prompt: 18 panels.

Older Bench Witness CLIs (`bw.sam_events`, `bw.judge`, `bw.ablation`, `bw.render`) are unchanged.

## Ground truth

Per car, write `runs/<car>/truth.yaml`; schema in `docs/truth-schema.md`. The gate raises, naming the file, on a malformed one.

## The gates

Oct 29 SAM + Voice gate (2 cars, 90 s each, 5 gate defects, 10 claims). PASS needs all four:

1. At least 4 panel masks persist in at least 80% of frames, zero door or wheel ID swaps.
2. SAM + Wonder names the correct panel for at least 4 of 5 defects.
3. At least 3 of 4 false claims caught, at most 1 false flag among the 6 true claims, glossy clean panel flagged at most once.
4. Voice maps at least 8 of 10 claims to the correct frame window (plus or minus 2 s).

Failing 1, 2 or 4 means option C only. Failing only 3: log a deviation, fresh sealed claims, re-run once. Thresholds live in `bw/gate.py` (`THRESH`) and a test checks they match the protocol text.

Oct 30 kill test: pooled over all cars, report k/N real defects, false flags per clean panel with denominator, Wilson 95% CI, run agreement across 3 runs. Planted defects are a separate line, never in recall.

Spend: the Oct 29 gate must cost under $5. `bw.run_car` refuses to start past $40 total until `results/gate.json` has `pass: true`, then the cap is $90.

## Oct 29 commands

```bash
cd /Users/parthsingh/Developer/bench-witness
uv run python -m bw.seal docs/walkaround-witness-protocol-v1.md   # no <<FILL>> allowed; writes docs/protocol.sha256
uv run python -m bw.run_car runs/c01 --arms sam_crops --runs 1    # gate needs only sam_crops; defaults (4 arms x 3 runs) are the Oct 30 ablation
uv run python -m bw.run_car runs/c02 --arms sam_crops --runs 1
uv run python -m bw.gate runs/c01 runs/c02                        # GATE: PASS or GATE: FAIL [c1, c4]; writes results/gate.json
```

Put `video.mp4` (and `truth.yaml`) in each run dir first. A one-car `run_car` gate score always lists `protocol` in its fails (the 5 defects / 10 claims span both cars); only the two-car `bw.gate` result counts. Cost check: `uv run python -m bw.run_car runs/c01 --arms sam_crops --runs 1 --dry-run` prints the itemised upper bound, spend so far and the cap, then exits without an API call. The bound counts 15 SAM requests (4 privacy + 9 panel + one re-init allowance each for door and wheel, at least 50 frames each, $0.0002 per frame on the 10 fps copy), Voice at $0.18 per hour, Wonder `whole_video` at $0.16 per started 2 minutes per run, and $0.05 per frame-arm request (18 panels x runs). The cap check in `run_car` uses the same bound. A 90 s clip with `sam_crops` and 1 run comes to about $3.6 per car. API key: `MODEL_API_KEY` or the macOS Keychain.

## Sealing the protocol

1. Fill every `<<FILL>>` in `docs/walkaround-witness-protocol-v1.md`: named roles, cars, signed releases, shop cash, sealer and time.
2. Run `uv run python -m bw.seal docs/walkaround-witness-protocol-v1.md`. It refuses if any `<<FILL>>` remains and writes `<sha256>  <file>  <timestamp>` to `docs/protocol.sha256`.
3. From then on `bw.config.client()` checks the hash and refuses to run, naming the file, if the protocol was edited. Deviations are logged, not edited into the sealed file.

`BW_UNSEALED=1` bypasses the check. It is for tests and `scripts/price_probe.py` only; never set it for real runs.

## Privacy and consent

- Every car owner signs a release before their car is filmed (listed in the protocol).
- Plates, VINs, bystanders and other cars are masked (black fill) by `bw.privacy` before anything uploads. `judge_car` refuses a path not ending in `.masked.mp4` unless `allow_unmasked=True`; do not use that outside tests.
- SAM runs on the 10 fps, 1280-wide copy; Wonder and render use the masked 30 fps file.
- Seller text on screen is verbatim with name, handle, listing URL, price, location and dates stripped; the buyer signs that it is verbatim. No actor voices a seller.
- Claim one per utterance, at least 1.5 s of silence between claims. "Diarized" only if two real speakers exist.
- Uploaded files stay in the Files API until deleted; delete them when a run is done.

## Tests

```bash
uv run pytest -q   # offline, no network, no Meta API
```
