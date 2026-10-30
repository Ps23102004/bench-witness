# g From a Phone: measured data (copy to `docs/phys-data.md`, then fill)

This file holds data, not rules. It is not sealed. The rules and thresholds are in `docs/phys-protocol-v1.md`. `bw/phys/scoreboard.py` reads the filled copy. Units: metres, kilograms, seconds, mm where marked. Times are Pacific. `<<FILL>>` = fill after filming. Each value has one home; the scoreboard derives the rest (stretch, g_hat, combined SE).

Commit rule (protocol section 6): a clip's row is committed BEFORE that clip's first pipeline run; the T_pred block is committed BEFORE P5 is filmed.

## Site and phone
- Latitude (deg, 0.1) and elevation (m, 10): <<FILL>>
- Phone model; published photo horizontal FOV (deg): <<FILL>>
- Video-mode FOV calibration clip (no API call): tape length m, phone-to-tape distance m, tape length in px on a still, frame width px, FOV deg: <<FILL>>
- Ball: diameter mm, mass kg: <<FILL>>

## Pilot (protocol section 2, item 9; never in any k/n)
| id | attempt | fps | ball tracked % | box within 1 radius in 10 eye-checked frames | card found % | scale_rel_unc | samples | pass/fail | change made before re-pilot |
|---|---|---|---|---|---|---|---|---|---|
| P0 | 1 | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> |
| F0 | 1 | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> |

## Clips (one row per filmed clip; a re-take takes a new row such as P1b)
L = pivot to top of ball + ball radius (pendulums only). d = card wall offset (0 if the card is on a stand in the motion plane). D = camera distance. Frame budget = fall time x fps (drops only).
| id | system | L m | fps set | ffprobe avg / r frame rate | orientation | resolution | tripod y/n | D m | d m | raw filename | raw creation_time | raw sha256 | video.mp4 sha256 | trim start s | trim end s | frame budget |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | pendulum | <<FILL>> | <<FILL>> | <<FILL>> | landscape | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | n/a |
| P2 | pendulum | <<FILL>> | <<FILL>> | <<FILL>> | landscape | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | n/a |
| P3 | pendulum | <<FILL>> | <<FILL>> | <<FILL>> | landscape | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | n/a |
| P4 | pendulum | <<FILL>> | <<FILL>> | <<FILL>> | landscape | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | n/a |
| F1 | free fall | n/a | <<FILL>> | <<FILL>> | portrait | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> |
| F2 | free fall | n/a | <<FILL>> | <<FILL>> | portrait | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> |
| S1 | spring | n/a | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | n/a |
| S2 | spring | n/a | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | n/a |
| P5 | pendulum (held out) | <<FILL>> | <<FILL>> | <<FILL>> | landscape | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | n/a |

## Spring (claim C; this table owns the spring masses and lengths)
| id | hanging mass kg (S2 = ball + washers) | spring's own mass kg | m_eff kg (hanging + spring / 3) | unloaded hanging length m | loaded rest length m |
|---|---|---|---|---|---|
| S1 | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> |
| S2 | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> | <<FILL>> |

## Held-out prediction (claim D), committed before P5 is filmed
L5 lives only in the P5 row of the clip table. The scoreboard recomputes g_hat and T_pred and checks this value to 0.1%.
- T_pred = predict_pendulum_period(L5, mean g of P1 and P4) (s): <<FILL>>
- Written at (time): <<FILL>>

## Filming session manifests (every video file on the phone from each session)
| session date | filename | creation_time | duration s | clip id, RE-TAKEN, or "not a clip: reason" |
|---|---|---|---|---|

## Failure log (write BEFORE any re-take, and before the original is run)
| original id | re-take id | reason (camera moved / object left frame / object hit something / card missing or off-plane / light changed / stopped early) | raw-video time that shows it | logged at |
|---|---|---|---|---|

## Deviations from the sealed protocol
| when | what changed | why | clips affected |
|---|---|---|---|
