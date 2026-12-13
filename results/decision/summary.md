# Agent 4 evaluation

13 presets x 5 seeds (seeds 42..446), closed loop, identical agents 1-3 / sensors / link in every variant.

| variant | runs | mission_completion | unsafe_exposure_s_mean | runs_with_unsafe_exposure | abort_rate | unnecessary_abort_rate | rtb_rate | rtb_arrival_rate | rtb_miss_m_mean | reaction_s_max | latency_ms_max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| always_continue | 65.000 | 1.000 | 30.692 | 0.308 | 0.000 | 0.000 | 0.000 | - | - | - | 84.488 |
| abort_on_alarm | 65.000 | 0.077 | 0.000 | 0.000 | 0.923 | 0.615 | 0.923 | 0.750 | 3.336 | 3.000 | 63.980 |
| agent4 | 65.000 | 0.692 | 0.092 | 0.092 | 0.477 | 0.169 | 0.308 | 1.000 | 3.113 | 0.000 | 56.215 |
| agent4_hold15 | 65.000 | 0.569 | 0.092 | 0.092 | 0.477 | 0.169 | 0.431 | 0.821 | 3.276 | 0.000 | 144.997 |
| agent4_hold60 | 65.000 | 0.692 | 0.092 | 0.092 | 0.477 | 0.169 | 0.308 | 1.000 | 3.056 | 0.000 | 48.593 |
| agent4_comm+0.1 | 65.000 | 0.692 | 0.092 | 0.092 | 0.477 | 0.169 | 0.308 | 1.000 | 3.113 | 0.000 | 55.923 |
| agent4_threat+0.1 | 65.000 | 0.692 | 0.092 | 0.092 | 0.477 | 0.169 | 0.308 | 1.000 | 3.113 | 0.000 | 57.061 |

## Per preset (mean)

| preset | mission_completed · abort_on_alarm | mission_completed · agent4 | mission_completed · agent4_comm+0.1 | mission_completed · agent4_hold15 | mission_completed · agent4_hold60 | mission_completed · agent4_threat+0.1 | mission_completed · always_continue | unsafe_exposure_s · abort_on_alarm | unsafe_exposure_s · agent4 | unsafe_exposure_s · agent4_comm+0.1 | unsafe_exposure_s · agent4_hold15 | unsafe_exposure_s · agent4_hold60 | unsafe_exposure_s · agent4_threat+0.1 | unsafe_exposure_s · always_continue |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| barrage-link-loss | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 192.20 |
| clean-patrol | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| combined-threat-sweep | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 13.60 |
| comm-gps-denial-rtb | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 174.00 |
| constant-jammer-corridor | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| gps-denied-corridor | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| intermittent-reactive-threat | 0.00 | 1.00 | 1.00 | 0.40 | 1.00 | 1.00 | 1.00 | 0.00 | 0.20 | 0.20 | 0.20 | 0.20 | 0.20 | 1.00 |
| multi-threat-sweep | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 1.00 |
| partial-band-jamming | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| rapid-timeline-test | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| reactive-follower-jamming | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
| short-link-loss-hold-resume | 0.00 | 1.00 | 1.00 | 0.00 | 1.00 | 1.00 | 1.00 | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 17.20 |
| timeline-gps-outage-test | 0.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 1.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 | 0.00 |
