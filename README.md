# FYPUAVsSystem

Multi-Agent Anti-Jamming System for UAV Communication. This is a simulation-based Final Year Project. Detailed project instructions and results are in `CLAUDE.md`.


Running: venv\Scripts\python.exe -m src.backend.app

## Status

| Component | Status |
|---|---|
| Agent 1: Jammer Detection | v1 implemented and tested |
| Agent 2: Navigation Recovery | v1 implemented and tested (GPS/INS EKF) |
| Agent 3: Secure Communication / Recovery | v1 implemented and tested (915 MHz link) |
| Agent 4: Decision and Coordination | v1 implemented and tested (rules + weighted severity, closed-loop hold / RTB) |
| Simulation environment | Implemented (scenario-driven replay of JamShield data; map and timeline modes) |
| Multi-agent orchestration | Implemented; all four agents live, Agent 4 flies the simulated UAV (hold / return to base) |
| Operations console | Implemented (FastAPI + web console with scenario builder) |
| Research dashboard | Implemented (Streamlit): Agent 1 analysis pages |

## Agent 1: Jammer Detection (v1)

Dataset: JamShield (20 CSV files, 92,486 rows).

The first Random Forest scored 100% on a random 80/20 split. On held-out scenario files, however, its false alarm rate was 95.8%. Diagnosis showed that the `tx_*`/`rx_*` features are cumulative counters that identify the recording session rather than the jamming.

The v1 detector uses the 4 per-antenna noise-floor measurements. During training it leaves out attack rows recorded while an intermittent jammer was most likely inactive.

| Evaluation: 64 held-out benign/attack file pairs (fold mean) | Accuracy | Recall | F1 | False alarm rate |
|---|---:|---:|---:|---:|
| Baseline (37 features) | 0.4072 | 0.9779 | 0.5476 | 0.9584 |
| v1 (noise floor, filtered training) | 0.9135 | 0.8120 | 0.8724 | 0.0327 |

Known limitations:
- Recall is limited because labels are per file and random/reactive jammers are intermittent.
- data_benign_2 still produces about 13% false alarms.
- Only jammers that raise the noise floor can be detected.

## Setup

Use the project virtual environment. The results are reproducible only with scikit-learn 1.9.1.

```powershell
python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Commands (run from the repository root)

```powershell
venv\Scripts\python.exe scripts\validate_jamshield.py                # dataset audit
venv\Scripts\python.exe scripts\diagnose_feature_shift.py            # distribution-shift diagnostics
venv\Scripts\python.exe -m src.agents.jammer_detection_experiments   # 64-pair experiments (~25 min)
venv\Scripts\python.exe -m src.agents.jammer_detection_agent         # train/load v1 model + demo
```

Note: `python -m src.agents.jammer_detection` reruns the original baseline and overwrites `results/jammer_detection/scenario_fold_results.csv` and `models/jammer_detection_rf.joblib`.

## Operations console (main demo)

```powershell
venv\Scripts\python.exe -m src.backend.app
```

Then open **http://localhost:8000**. This is a dark command-and-control style console with two views.

**OPERATIONS:** pick a scenario, press START, and watch:
- the UAV fly across a tactical map with jammer zones;
- live link telemetry (noise floor, attack probability, SINR);
- the agent status board;
- the Agent-4 decision panel (action, severity, reasons, hold countdown, return-to-base ETA);
- a ground-truth vs detection timeline;
- the event log.

When the mission ends, an after-action report appears (exportable as JSON).

**SCENARIO BUILDER:** create, edit and save scenarios in either mode:
- **Map mission:** place waypoints, the GCS and jammer zones, each zone with its own JamShield jamming recording, radius and replay start row.
- **Timeline:** a sequence of benign and jamming phases while the UAV loiters.

Scenarios are stored as JSON in `scenarios/`. The thirteen built-in presets are read-only; use "Save as" to copy one. Each jammer zone can jam the **comm link**, **GPS** (with its own GPS radius), or both, and has a **915 MHz RF mode**: partial-band, random-hop, reactive follower or barrage. Timeline phases can be marked "GPS jammed" and given an RF mode. Each scenario also sets Agent 4's **hold timeout** and **control mode**: *active* (Agent 4's HOLD / RTB commands fly the UAV) or *advisory* (it decides and explains, but the UAV keeps flying the plan).

### How the simulation works
Each tick (default 1 s, one poll):
1. The UAV flies its route (straight legs joined by coordinated 30°-bank turns) or its loiter orbit.
2. The engine decides the comm-link condition: inside a comm-jammer zone or jamming phase, the jamming recording; otherwise the benign recording. It takes the next **real JamShield row** for that condition.
3. It simulates **IMU samples (10 Hz)** and one **GPS epoch**. GPS signal strength (C/N0) drops near GPS jammers.
4. The orchestrator runs Agent 1 → Agents 2 and 3 → Agent 4.
5. Agent 3's radio settings and Agent 4's flight command (MISSION / HOLD / RTB) are applied for the next second (closed loop).

### Modelling notes
- The map is a notional km grid, not real geography.
- Link data is replayed recorded data, not an RF propagation model.
- Each jamming recording starts at a seeded random point (`seed`), unless a start row is set. Replaying from row 0 would always meet the jammer while it is still idle, because the recordings start before it switches on.
- Inside random and reactive zones some polls are genuinely quiet (the jammer is off). The report shows these as "jammer-idle polls".
- **GPS model:**
  - C/N0 = min(45, 28 + 20·log₁₀(d / r_gps)) dB-Hz, so the GPS radius is where C/N0 reaches the 28 dB-Hz tracking threshold;
  - fewer than 4 satellites means no fix;
  - measurement noise grows as C/N0 falls.
- **IMU and GPS errors are assumed typical consumer-grade MEMS and civil-GPS values.** Navigation is 2-D at constant altitude.
- "Safe hover" is modelled as a **holding orbit** (radius v²/(g·tan 30°) ≈ 0.2 km at 120 km/h), because the airframe flies coordinated turns at cruise speed. Return to base steers on Agent 2's **estimated** position, so navigation error shows up as the miss distance at base. There is no battery model.

### Tests
```powershell
venv\Scripts\python.exe tests\test_navigation.py
venv\Scripts\python.exe tests\test_communication.py
venv\Scripts\python.exe tests\test_simulation.py
venv\Scripts\python.exe tests\test_backend.py
venv\Scripts\python.exe tests\test_decision.py
```

## Agent 4: Decision & Coordination (v1)

Specified in the FYP-I Progress Report (p.9): rule-based logic with weighted agent inputs, severity Low/Medium/High, response under 1 s, actions Continue / Hover / Return to Base, plus INS-only navigation. Code: `src/agents/decision_coordination.py`, closed-loop flight in `src/simulation/flight.py`.

**Inputs** are agent outputs only. Its position is Agent 2's *estimate*, never the simulated truth.

**Weighted severity.** Each agent's output becomes a hazard score from 0 to 1:
- **link:** from Agent 3's link state, and never below the packet loss;
- **navigation:** from Agent 2's mode and 95% error bound;
- **threat:** Agent 1's attack probability, averaged over 5 s.

S = 0.45·link + 0.35·nav + 0.20·threat gives LOW (< 0.30), MEDIUM or HIGH (≥ 0.60). HOLD is at least MEDIUM and RTB is HIGH. The weights set the **severity** shown to the operator. The **action** comes from the rules below.

**Safety rules** (first match decides; every decision lists its rule and reasons):

| Rule | Condition | Action |
|---|---|---|
| R1 | already returning | RETURN TO BASE (latching) |
| R2 | link lost **and** navigation on INS only | RETURN TO BASE at once (holding blind is unsafe) |
| R3 | INS 95% bound > 150 m | RETURN TO BASE |
| R4 | link lost, or Agent 3 out of mitigations | SAFE HOLD; RTB if not restored within the hold timeout (30 s, per scenario) |
| R5 | GPS lost / degraded, link OK | CONTINUE · INS-ONLY NAVIGATION |
| R6 | link degraded / recovering | CONTINUE · COMM RECOVERY |
| R7 | Agent 1 alarm only | CONTINUE · HEIGHTENED MONITORING (a single detector never aborts) |
| R8 | otherwise | CONTINUE MISSION |

A hold ends only after the link has been nominal for 5 s with PDR ≥ 90%. Lower-ranked "continue" actions must persist for 3 s before they replace a higher one.

**Closed loop.** In *active* control:
- **HOLD** flies a holding orbit tangent to the track. The UAV rejoins the route where it left it.
- **RTB** steers to base on Agent 2's estimate and orbits overhead.

**Evaluation** (`scripts/evaluate_decision.py` → `results/decision/`): 13 presets × 5 seeds. Agents 1–3, sensors, link and jammers are identical in every policy.

| Policy | Missions completed | Unsafe exposure (mean s / runs) | Unnecessary aborts | RTB reached base | RTB miss at base |
|---|---:|---:|---:|---:|---:|
| Always continue (no coordination) | 100% | 30.7 s / 31% | 0% | — | — |
| Abort on any Agent 1 alarm | 8% | 0 s / 0% | 62% | 75% | 3.3 m |
| **Agent 4** | **69%** | **0.09 s / 9%** | **17%** | **100%** | **3.1 m** |

- **Unsafe exposure** = seconds flying the mission while the link is LOST, or while the true navigation error exceeds 150 m.
- **Unnecessary abort** = a hold or RTB in a run where "always continue" had no unsafe exposure on the same seed.
- Agent 4 removes almost all unsafe exposure, and completes about 9× more missions than abort-on-alarm.
- The residual 0.09 s is the one tick between Agent 3 declaring LOST and the hold taking effect. Decisions are made in the same tick (reaction 0 s).
- **Sensitivity:** a 15 s hold timeout lowers completion to 57%, because some holds time out into RTB; 60 s matches 30 s. Changing the weights by ±0.1 changes no action, as expected, since actions are rule-driven.
- Compute time per decision is under 1 ms single-threaded. The table's maximum of 56–145 ms was measured while 6 runs shared the CPU; it is still under the 1 s spec.

**Limitations:**
- Rules and thresholds are design choices, not learned.
- The airframe is 2-D with no battery or endurance model.
- "Hover" is a holding orbit.
- RTB is not re-evaluated once committed.
- Some aborts are conservative: about 17% of runs where the mission would have been safe.

## Agent 3: Secure Communication / Communication Recovery (v1)

The FYP specifies a **915 MHz telemetry band** (Progress Report, p.6–9). The UAV–GCS link is modelled in `src/simulation/link915.py` as a long-range FHSS modem of the SiK / RFD900 class:
- **Channels and power:** 50 channels across 902.4–927.6 MHz, 20–30 dBm transmit power, 3 dBi antennas.
- **Robustness options:** air data rates of 64/32/16/8 kbps, optional FEC (+3 dB) and hop dwell times of 50–5 ms.

**Link physics**, all documented assumptions:
- free-space path loss;
- thermal noise of −174 dBm/Hz + 10·log₁₀(B) + 6 dB noise figure;
- 3 dB shadowing;
- jammer power summed per channel;
- packet error rate as a logistic function of SINR;
- binomial packet delivery.

**Jammer RF modes** (per zone):
- **partial-band:** half of the channels;
- **random-hop:** a random 40% of channels, redrawn every second;
- **reactive follower:** chases the channel in use after 8 ms;
- **barrage:** every channel.

Jammer EIRP is calibrated so the **zone edge receives −80 dBm**, the spec's RSSI threshold. Inside a zone the jammer's on/off timing follows the replayed JamShield row, so Agents 1 and 3 see the same intermittency.

**Agent 3** (`src/agents/communication_recovery.py`) sees only modem measurements: RSSI, noise, SNR, packet counts and a per-channel noise scan. It never sees the jammer setup.
- **States:** NOMINAL → DEGRADED → RECOVERING → RESTORED / LOST, using the spec thresholds (RSSI −80 dBm, SNR 12 dB from the 10–15 dB range, PER 10%). The LOST timeout is 3 s.
- **Diagnosis:** distinguishes wideband jamming, reactive (follower) jamming and range limits. A noise-floor reference anchored to the radio's thermal floor stops a slowly approaching jammer from being learned as "normal".
- **Recovery ladder:**
  1. the targeted fix for the diagnosis;
  2. re-synchronise (3 attempts);
  3. **adaptive frequency hopping**: exclude jammed channels after a 2 s switching delay;
  4. faster hopping;
  5. transmit power;
  6. robust mode (FEC, then lower data rate);
  7. otherwise **link lost → recommend hover / return to base** (Agent 4's decision).
- **Step-down:** settings return to normal once the threat passes, probing with rollback and exponential backoff so it doesn't oscillate.
- **Security:** link encryption state is **simulated** (AES-128-CCM label, key epoch). The session is re-keyed after a lost link is re-established.

**Evaluation** (`scripts/evaluate_comm_recovery.py`, 50 seeds per cell, 120 s jamming, results in `results/communication/`): packet delivery ratio during jamming.

| Jammer | Distance to GCS | Static radio | AFH only | **Agent 3** |
|---|---|---:|---:|---:|
| Partial-band | 5–20 km | 50% | 98% | **98%** (median restore 4 s) |
| Random-hop | 5 / 10 / 20 km | 60% | 60% | **93% / 82% / 63%** |
| Reactive follower | 5–20 km | 16–18% | 16–18% | **87–91%** |
| Barrage | 5 / 10 / 20 km | 2% / 0% / 0% | same | **83% / 54% / 9%** (→ LINK LOST, Agent 4) |

- Agent 3 is never worse than the static radio.
- Barrage far from the GCS is not recoverable, which is physics, not a defect.
- Robust mode trades throughput for reliability: under random-hop jamming, 38 → 8 kbps. That suits command and telemetry traffic.

**Limitations:**
- simulated RF environment (no multipath or terrain);
- no real cryptography;
- no spoofing model;
- Agent 1 still detects from JamShield Wi-Fi features, used as a proxy for the 915 MHz link.

## Agent 2: Navigation Recovery (v1)

Agent 2 is a GPS/INS **extended Kalman filter** (`src/agents/navigation_recovery.py`).
- **State:** 8 values: position, velocity, heading, accelerometer bias (×2), gyro bias.
- **Prediction:** at the 10 Hz IMU rate.
- **Update:** from GPS position and velocity at 1 Hz.

It checks GPS quality itself, using a different mode for each situation:

| Mode | Condition |
|---|---|
| **INS ONLY** | No fix, fewer than 4 satellites, or C/N0 < 28 dB-Hz |
| **GPS DEGRADED** | C/N0 < 35 dB-Hz, with 3 dB hysteresis |

A χ² innovation gate rejects GPS fixes that disagree with the filter. **Agent 1's jamming alarm tightens this gate** (99.9% → 99%) as an early warning. GPS is trusted again after 3 good fixes. Agent 2 reports its 95% error ellipse and a recommendation, for example "hold position / return to base" when the 95% bound exceeds 150 m. Agent 4 makes the decisions.

**Evaluation** (`scripts/evaluate_navigation.py`, 50 seeds per cell, results in `results/navigation/`): end-of-outage horizontal error, straight path at 120 km/h.

| GPS outage | Agent 2 (EKF), mean / 95th pct | Naive dead reckoning, mean | Hold last GPS fix |
|---|---:|---:|---:|
| 30 s | 2.9 / 4.9 m | 16 m | 1,000 m |
| 60 s | 9.3 / 16.5 m | 68 m | 2,000 m |
| 120 s | 38 / 67 m | 275 m | 4,000 m |
| 180 s | 90 / 154 m | 623 m | 6,000 m |

- **Uncertainty is honest:** the true error stayed inside the 95% bound in 96–100% of runs. Mean NEES was 1.9–2.5 against an ideal 2.0, so the filter is slightly optimistic on long outages.
- **Recovery:** back under 10 m within 2 s of GPS returning.
- **Turning paths:** similar results (`outage_summary.csv`).

## Research dashboard (Agent 1 analysis)

```powershell
venv\Scripts\streamlit.exe run dashboard/app.py
```

This opens http://localhost:8501. Pages:
- **Overview:** architecture, agent status and headline results.
- **Live scenario replay:** play any recording poll by poll and watch Agent 1 decide.
- **Jamming onset demo:** benign traffic followed by a jammer switching on, with detection delay.
- **Evaluation results:** all experiments, per-scenario results, confusion matrices and the threshold trade-off.
- **Why the baseline failed:** the diagnosis, step by step.
- **Dataset explorer:** the 20 recordings and their features.

The dashboard is display-only: it reads the saved model and result files and never trains or writes anything. The Inter font loads from Google Fonts; offline, it falls back to the system sans-serif.

## Using Agent 1

```python
from src.agents.jammer_detection_agent import JammerDetectionAgent

agent = JammerDetectionAgent.load()
agent.assess({
    "per_antenna_noise_floor_1": -78, "per_antenna_noise_floor_2": -80,
    "per_antenna_noise_floor_3": -77, "per_antenna_noise_floor_4": -81,
})
# -> {'attack_detected': True, 'predicted_class': 'Jamming Attack',
#     'attack_probability': ..., 'benign_probability': ..., 'confidence': ..., 'inference_ms': ...}
```

## Layout

```text
frontend/                  operations console UI (index.html, css/, js/)
scenarios/                 scenario JSON files (13 read-only presets + operator scenarios)
src/backend/               FastAPI server (REST + websocket) for the console
src/simulation/            recordings catalogue, scenario models, engine, after-action metrics
src/orchestration/         agent adapters (all four agents) and orchestrator
tests/                     navigation, communication, decision, simulation and backend tests
dashboard/                 Streamlit research dashboard (app.py, common.py, views/)
data/                      JamShield CSVs (never modified)
models/                    jammer_detection_rf.joblib (baseline), jammer_detection_rf_noise_v1.joblib (v1)
results/jammer_detection/  scenario_fold_results.csv (baseline), diagnostics/, experiments/
scripts/                   validate_jamshield.py, diagnose_feature_shift.py
src/agents/                jammer_detection.py (baseline), jammer_detection_experiments.py, jammer_detection_agent.py (v1)
src/utils/                 dataset_loader.py, feature_engineering.py
```
