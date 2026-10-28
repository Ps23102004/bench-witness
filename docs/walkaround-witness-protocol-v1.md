# Walkaround Witness: pre-registration protocol v1 (fill every <<FILL>> before sealing)

Seal rule: no API call is made until this file has no `<<FILL>>` left and its sha256 is recorded in `docs/protocol.sha256` with a timestamp. A blank role at midnight on Oct 28 counts as a gate miss: switch to option C. Source of the rules: `00 - Inbox/roast-sessions/2026-10-28-meta-rebrainstorm/verdict-v3.md` plus the round-4 amendments in `verdict-final.md`. Dates are Pacific time.

## Named roles (literal names only)
- Planter (plants defects, writes the 10 claims, seals them): <<FILL name>>
- Blind scorer (not the planter, not Parth): <<FILL name>>
- Truth source (body shop / mechanic / estimator; blind to the tool): <<FILL name, business, phone>>
- User (named buyer with a written report, or a named mechanic): <<FILL name>>
- Physics TA for option C: <<FILL name>>
- Releases signed by every owner before their car is filmed: <<FILL list of owners and dates>>

## Cars (at least 4 for the kill test; 2 for the Oct 29 gate)
| Car | Owner | Role (gate / kill test / buyer's car) | Panel checklist signed by estimator (path) |
|---|---|---|---|
| <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> |

## Ground truth
- N = 10 REAL, documented, panel-level defects across at least 4 cars (pre-registered). Planted defects (paint-colored scuffs; tape only in the demo) are a synthetic control on a separate line, never counted in recall.
- One page per car: every panel marked damaged or clean, signed by the estimator. Estimates without this checklist do not count toward clean-panel denominators. Carfax-style reports do not count.
- Panel vocabulary (identical for every arm, 18 terms, matches `bw/car_panels.PANELS`): front bumper, hood, windshield, roof, trunk lid, rear bumper, front-left door, front-right door, rear-left door, rear-right door, front-left fender, front-right fender, rear-left quarter, rear-right quarter, front-left wheel, front-right wheel, rear-left wheel, rear-right wheel. Tire wear is judged as a condition of the wheel panel.
- Panel false flag (kill test, defined now): a panel the truth table marks clean for which a Wonder finding reports damage (any condition other than clean or unverifiable). Counted per clean panel; planted panels are excluded from the clean denominator.
- Claim false flag (Oct 29 criterion 3, defined now): a TRUE claim whose ledger row is CONTRADICTED. UNVERIFIABLE is never a flag of either kind.

## Claims and Voice
- 10 claims, 6 true and 4 false, authored and sealed by the planter. Claims are spoken one per utterance while the camera is on the panel, with at least 1.5 s of silence between claims; Voice Transcribe keyword biasing on the panel vocabulary. "Diarized" is claimed only if two genuine speakers exist in the audio.
- Seller text shown on screen is verbatim, with name, handle, listing URL, price, location and dates stripped; the buyer signs an attestation that the text is verbatim. No actor voices a seller.

## Arms (identical panel vocabulary in every prompt)
1. Whole-video Wonder. 2. Wonder on SAM-tracked panel crops. 3. Voice-selected frames vs uniformly sampled frames at an equal budget of 12 frames per panel.
Three runs per clip, majority vote, run-agreement rate reported.

## Oct 29 SAM + Voice gate (2 cars, 90 s each: waist-height walkaround, three one-foot passes front, driver side, rear, and a full lap; 5 gate defects of which at least 2 are real; 10 claims)
Pass when ALL hold: (1) at least 4 panel masks persist in at least 80% of frames, zero door or wheel ID swaps across the corner turns and the lap; (2) SAM+Wonder names the correct panel for at least 4 of 5 defects (Wonder-only logged, not gating); (3) at least 3 of the 4 false claims caught with at most 1 false flag among the 6 true claims, and the glossy clean panel in direct sun is flagged at most once; (4) Voice turn timestamps map at least 8 of 10 claims to the correct frame window (+-2 s).
Stop-loss 9 PM Oct 29: failing 1, 2 or 4 means option C only, from Oct 30 morning. Failing only 3: log a deviation, the planter writes fresh sealed claims, re-run criterion 3 once, blind-scored; a second failure switches to C.
User and truth gate, same time: named user with a written panel-level report in hand, and at least 2 estimated cars confirmed. Miss = switch to C; one exception at Oct 30 6 PM: at least 9 of 10 real defects with 0 false flags AND a written, attributable one-line statement from the truth-source mechanic (who then counts as the user).

## Oct 30 kill test
Pooled over all cars: report raw k/N real defects, false flags per clean panel with the clean-panel denominator, Wilson 95% CI, run-agreement rate, every filmed car in the matrix, no post-hoc exclusions. If fewer than 8 real defects exist by 6 PM: publish k/N with the CI, drop 'recall' from the headline, say 'N cars' with no generalization line. Hook is filled from the buyer's written report only (no-buyer branch: "TEST CLAIM (friend-written): '...'") and locked after the kill test and a five-stranger test (at least 4 of 5 say what it does).

## Budget
Credits: $40 total across A and C until the Oct 29 gate passes; $15 reserve untouched; $30 held for the Nov 3 demo; never commit above $134. Shop/estimate cash is separate: <<FILL amount and payer>>.

## Seal
Sealed by: <<FILL>> on <<FILL date time>>. sha256 recorded in `docs/protocol.sha256`.
