# g From a Phone: filming guide

> **For the pre-registered runs, `docs/phys-protocol-v1.md` overrides this guide**: the target phrase is "orange ball", pendulum amplitude at most 10 degrees, length measured from the pivot to the top of the ball plus the ball radius, and drops are not part of the test (SAM's 10 fps copy gives too few samples for a short fall).


The pipeline (`uv run python -m bw.phys.run runs/pNN/video.mp4 --target "red ball" --reference "credit card" --length-m 0.5`) tracks one object with SAM 3.1, sets the scale from a reference of known width, fits five candidate models (free fall, damped pendulum, damped spring-mass, projectile, incline slide), and reports the chosen model's parameters with standard errors. Every number comes from the fit. A bad clip makes a bad number, so film carefully.

## Setup checklist

1. **Tripod or a phone propped on something solid.** Any camera motion shows up as object motion. Do not zoom or refocus during the take.
2. **High-contrast object on a plain background.** A red or orange ball in front of a white wall or sheet works best. Avoid patterned backgrounds, moving people, and look-alike objects in frame. Use the same short noun phrase for `--target` that a stranger would use ("red ball", not "the thing on the string").
3. **Scale card in the same plane as the motion.** Tape a credit card (85.6 mm), A4 sheet (297 mm long edge), US letter sheet (279.4 mm) or 30 cm ruler flat against the backdrop, level and at the same distance from the lens as the moving object. If it sits nearer or farther, the scale is wrong by the ratio of the distances. Any other object works with `--reference-width-mm`. A measured mm-per-pixel works with `--scale-mm-per-px`.
4. **Camera square to the plane of motion**, about 1 to 2 m away. Keep the lens at the height of the motion's centre to limit perspective error. Fill most of the frame with the motion.
5. **60 fps if the phone has it.** SAM runs on a 10 fps copy, so fast events need longer takes: a 0.5 s drop gives only about 5 samples at 10 fps. Prefer slow, long motions (pendulums and springs), or drop from 1.5 m or higher.
6. **Keep the object in frame the whole time.** For oscillators, record at least 3 full swings (5 to 10 is better, because tau needs visible decay). The run refuses any track with fewer than 30 samples (3 s at 10 fps).
7. **Good, steady light.** Indoor flicker and motion blur shrink and stretch boxes. Use daylight or a bright lamp.

## Measuring the knowns

- Pendulum `--length-m`: measure from the pivot to the **centre** of the bob, not to its bottom. Keep the swing under about 15° (amplitude < 0.25 L). The fit uses the small-angle formula, and a larger swing gives a longer period and a low g.
- Spring `--mass-kg`: weigh the hanging mass on a kitchen scale. The spring's own mass adds about a third of itself to the effective mass.

## Systems worth showing (unknown-parameter demos)

| System | What the fit measures | Command flags | Held-out check a judge can run |
|---|---|---|---|
| Pendulum, known length | g = 4π²L/T₀² | `--length-m` | Film a second length; compare its period with `predict_pendulum_period(L2, g)` |
| Pendulum, unknown length | L assuming g = 9.81 (`L_if_g_9.81`) | none | Measure the string with a tape after the fit |
| Damped spring-mass | T, tau, and k = m·4π²/T₀² | `--mass-kg` | Hang a second mass and predict the new period from k |
| Dropped coffee filter | Free fall fails (high residual, g far below 9.8); the residual shape shows drag. Report the early-time g and the terminal velocity read off the track | none | Stack 2 or 4 filters: terminal velocity should scale with √(mass) for quadratic drag |
| Ball drop | g from the free-fall fit, with scale uncertainty included | `--reference` | Drop from a different height |
| Car on a ramp | a along the incline; `g_if_frictionless` = a / sin θ (an upper bound with friction) | `--reference` | Change the ramp angle |

Drag needs its own model, which the pipeline does not fit yet. The coffee filter demo shows the free-fall model failing on the evidence: a large ΔAIC and structured residuals.

## After filming

- Name runs `runs/p01/video.mp4`, `runs/p02/...`. Outputs land beside the video: `trajectory.json`, `fits.json`, `report.html`, `overlay.mp4`.
- Check `overlay.mp4` first. The yellow fitted curve should sit on the cyan tracked dots. If it does not, the tracking or the scale is wrong, not the physics.
- `--no-wonder` runs with no API call and picks the lowest-AIC model. Reruns with the same video and phrases are free, because SAM and the judge are cached.
