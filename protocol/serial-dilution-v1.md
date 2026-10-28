# Protocol SD-1: 1:10 serial dilution of a dye stock (teaching-lab version)

Bench Witness test protocol. It is modeled on the standard intro-biology / microbiology serial
dilution, but uses food dye and water so it is safe to run at a desk.

## Why this protocol
- Real teaching labs use serial dilution, and students make the same mistakes in it again and again: they skip the mix step, reuse a tip between tubes, transfer from the wrong tube, or skip a tube.
- Every step has a clear physical event that SAM 3.1 can track: an opaque, colored object moves into or out of an area. The liquid itself never has to be tracked.

## Materials (opaque, color-coded, nothing clear)
| Item | Color / marking | SAM prompt |
|---|---|---|
| Stock cup (dye solution) | black opaque cup, label "S" | "black cup" |
| Tubes 1–4 | opaque tubes or small opaque cups with caps: red, orange, yellow, green (in that order, left to right in a rack) | "red tube", "orange tube", ... |
| Water bottle | blue bottle | "blue bottle" |
| Transfer dropper / pipette | 1 mL graduated plastic dropper, or a 1 mL pipette with tips | "dropper" |
| Tip box | white box | "white box" |
| Waste cup | purple cup, label "W" | "purple cup" |
| Gloves | bright nitrile (blue or purple) | "gloved hand" |
| Rack | a fixed spot on the desk, taped outline | none |

Camera: phone on a tripod, top-down or 45° from the front. The whole rack, stock and waste must be in frame. Use fixed lighting, 1080p, at least 30 fps, landscape. Do not move the camera during a run.

## Steps (canonical order)
| # | Step | Observable event (what proves it happened) |
|---|---|---|
| 1 | Put on gloves. | Gloved hands enter the frame before any tube is touched. |
| 2 | Add 9 mL water to each of tubes 1–4 (four pours; tube order does not matter). | The blue bottle goes over each tube once. |
| 3 | Take a fresh tip / clean dropper. | Hand at the white box, then the dropper is in the hand. |
| 4 | Transfer 1 mL from stock S to tube 1. | Dropper goes S, then the red tube. |
| 5 | Cap tube 1 and invert 3 times to mix. | The red tube is lifted and rotated 3 times, then put back. |
| 6 | Discard the tip into waste, then take a fresh tip. | Dropper goes to the purple cup, then the white box. |
| 7 | Transfer 1 mL from tube 1 to tube 2. | Red tube, then orange tube. |
| 8 | Cap and invert tube 2 three times. | The orange tube is rotated. |
| 9 | Discard tip, fresh tip. | Purple cup, then white box. |
| 10 | Transfer 1 mL from tube 2 to tube 3. | Orange tube, then yellow tube. |
| 11 | Cap and invert tube 3 three times. | The yellow tube is rotated. |
| 12 | Discard tip, fresh tip. | Purple cup, then white box. |
| 13 | Transfer 1 mL from tube 3 to tube 4. | Yellow tube, then green tube. |
| 14 | Cap and invert tube 4 three times. | The green tube is rotated. |
| 15 | Discard the final tip into waste. | Dropper goes to the purple cup. |

Narration is optional. If you narrate, say the step number and reagent out loud, for example "step seven, one mil, tube one to tube two". Voice Transcribe is keyword-biased to these terms: tube, stock, mix, invert, tip, waste, mil, step, red, orange, yellow, green.

A run should take 2–4 minutes. Keep each clip under 4 minutes (cost).

## Deviation catalog (what Bench Witness must catch)
| Code | Deviation | Example |
|---|---|---|
| SKIP_MIX | A mix step (5/8/11/14) is skipped. | Tube 2 is never inverted. |
| TIP_REUSE | A discard + fresh tip step (6/9/12) is skipped. | The same tip carries from tube 1 into tube 3. |
| WRONG_SOURCE | A transfer comes from the wrong tube. | Tube 3 is filled from tube 1 instead of tube 2. |
| ORDER_SWAP | A transfer happens before the previous tube was mixed. | Transfer 2→3 happens before tube 2 is inverted. |
| SKIP_TUBE | A whole dilution step is missing. | Tube 4 never receives a transfer. |
| NO_GLOVES | Tubes are handled before gloves go on. | |

**Same-color trap run** (where SAM should earn its place): swap the orange and yellow tubes for two identical gray tubes. Then do a WRONG_SOURCE between them. A video-only judge has to tell the two apart by position, while SAM tracks each tube's identity.

## Run plan (12 runs; labels are written BEFORE any model sees the video)
| Run | Performer | Script | Planted deviations |
|---|---|---|---|
| r01 | Parth | clean | none |
| r02 | Parth | scripted | SKIP_MIX (tube 2) |
| r03 | Parth | scripted | TIP_REUSE (step 9) |
| r04 | Parth | scripted | WRONG_SOURCE (tube 3 from tube 1) |
| r05 | Parth | scripted | ORDER_SWAP (2→3 before mixing tube 2) |
| r06 | Parth | scripted | SKIP_TUBE (tube 4) + NO_GLOVES |
| r07 | Parth | same-color trap | WRONG_SOURCE between the gray tubes |
| r08 | Parth | clean, fast pace | none |
| r09 | Person B | unscripted, given only this protocol sheet | labeled afterwards from the video by Parth, before any model runs |
| r10 | Person B | unscripted | same |
| r11 | Person C | unscripted | same |
| r12 | Parth | scripted, two deviations | SKIP_MIX (tube 3) + TIP_REUSE (step 6) |

Fill in `runs/rNN/labels.yaml` from `runs/labels.template.yaml` before running either arm (Wonder-only, or SAM events + Wonder). Commit the labels before the first model run, so the git history proves the labels came first.
