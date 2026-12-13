# CLAUDE.md — FYP 2 Master Project Instructions

# 1. Project Identity

**Project Title:** Multi-Agent Anti-Jamming System for UAV Communication

**Project Type:** Final Year Project (FYP 2)

**Research Area:**
- UAV Communication Systems
- Wireless Communication Security
- Radio Frequency (RF) Jamming Detection
- Multi-Agent Systems
- Artificial Intelligence and Machine Learning
- Navigation and Communication Recovery
- Simulation-Based Evaluation

**Project Repository:** `FYPUAVsSRC`

**GitHub Repository:** `https://github.com/MBIlalsheikh05/FYPUAVsSRC`

**Programming Language:** Python 3.12.3

**Development Environment:** Windows 11, VS Code, PowerShell

**Project Approach:** Simulation-based research and evaluation. This is NOT a physical UAV hardware implementation.

---

# 2. Project Overview

The project aims to develop a Multi-Agent Anti-Jamming System for UAV communication.

Unmanned Aerial Vehicles (UAVs) depend on reliable wireless communication to exchange information with their Ground Control Station (GCS), receive commands, transmit telemetry, and maintain mission coordination.

Wireless communication can be disrupted by intentional RF jamming attacks.

A jamming attack can cause:
- Packet transmission failures.
- Increased packet retransmissions.
- Reduced communication reliability.
- Degraded signal quality.
- Loss of communication between UAV and Ground Control Station.
- Potential disruption of UAV navigation and mission execution.

The proposed system uses multiple specialized software agents to detect communication jamming, assess system conditions, and coordinate appropriate recovery strategies.

The project will be evaluated using datasets, machine learning, and simulation-based experiments.

It does not require physical UAV hardware or real RF jamming equipment.

The system should demonstrate how coordinated agents can improve UAV communication resilience under simulated jamming conditions.

---

# 3. Main Research Objective

To design, implement, integrate, and evaluate a multi-agent anti-jamming framework capable of detecting jamming attacks, assessing communication and navigation disruptions, and coordinating suitable UAV recovery responses.

## Specific Objectives

1. Analyze UAV communication vulnerabilities under RF jamming attacks.
2. Develop a machine-learning-based Jammer Detection Agent.
3. Develop a Navigation Recovery Agent for simulated GPS/GNSS disruption.
4. Develop a Communication Recovery Agent to maintain or restore UAV-GCS communication.
5. Develop a Decision and Coordination Agent to coordinate recovery decisions.
6. Integrate the specialized agents into a unified multi-agent architecture.
7. Develop a simulation environment for evaluating UAV communication under jamming conditions.
8. Evaluate the proposed system using appropriate quantitative metrics and baseline comparisons.

---

# 4. Proposed Multi-Agent Architecture

The system contains four primary agents.

## Agent 1 — Jammer Detection Agent

**Status: v1 implemented and tested (2026-11-14). See Section 12 and Experiment 4 in Section 11.**

### Responsibility

Detect whether UAV communication is operating normally or experiencing a jamming attack.

### Input

Communication-related dataset features, including:

- RSSI
- SINR
- Packet transmission statistics
- Packet reception statistics
- Transmission failures
- Packet retransmissions
- Retry exhaustion
- Noise floor measurements
- Other validated communication indicators

### Processing

The agent analyzes communication features using machine learning.

Initial algorithm:
- Random Forest Classifier.

Potential algorithms for comparison:
- XGBoost.
- Other suitable classification models if justified experimentally.

### Output

The agent should produce:

- Attack detected: Yes/No.
- Predicted class: Benign or Jamming Attack.
- Prediction confidence.
- Attack probability.
- Benign probability.
- Additional attack classification only where the dataset supports reliable classification.

### Evaluation Metrics

- Accuracy.
- Precision.
- Recall.
- F1-score.
- Confusion Matrix.
- False Alarm Rate.
- Model inference time.

Do not claim that the agent can identify specific jammer types unless a validated experiment supports that functionality.

---

## Agent 2 — Navigation Recovery Agent

**Status: v1 implemented and tested (2026-11-14). See "Agent 2 v1 implementation" below.**

### Responsibility

Maintain or recover UAV navigation capability during simulated GPS/GNSS disruption.

### Research Direction

When GPS/GNSS signals become unavailable or unreliable, UAV navigation may become degraded.

The Navigation Recovery Agent will evaluate alternative navigation information.

Potential technologies:

- A-PNT (Assured Positioning, Navigation, and Timing).
- INS (Inertial Navigation System).
- IMU (Inertial Measurement Unit).
- Accelerometer measurements.
- Gyroscope measurements.
- Sensor fusion.
- Extended Kalman Filter (EKF), if appropriate.

### Potential Inputs

- Navigation availability.
- GPS/GNSS signal status.
- IMU measurements.
- Estimated UAV position.
- Velocity.
- Sensor noise.
- Navigation outage duration.

### Potential Outputs

- Navigation status.
- Estimated position or navigation state.
- GPS/GNSS disruption alert.
- Navigation confidence.
- Recovery recommendation.

### Important

The project is simulation-based.

Do not assume physical IMU sensors or hardware integration are required.

Do not implement EKF or other advanced navigation techniques without first establishing the simulation requirements and mathematical model.

### Agent 2 v1 implementation (2026-11-14)

**User decisions:**
- The project uses **"GPS"** terminology. GPS is one GNSS constellation, so this can be mentioned once in the report.
- Jammer zones can jam the comm link, GPS, or both.
- The estimator is a GPS/INS EKF.
- GPS-loss detection uses Agent 2's own GPS quality checks, with Agent 1's alarm as an early-warning cue. Agent 1 detects Wi-Fi link jamming, not GPS jamming.

**Simulation model:**
- **Path** (`src/simulation/path.py`): straight legs joined by coordinated-turn arcs, r = v² / (g·tan 30°), about 5.7 m/s² lateral acceleration.
- **Sensors** (`src/simulation/sensors.py`), all assumptions:
  - IMU at 10 Hz. Accelerometer: noise 0.02 m/s², turn-on bias σ 0.03 m/s², random walk 5e-4. Gyro: noise 0.05°/s, bias σ 0.01°/s, random walk.
  - GPS at 1 Hz. C/N0 = min(45, 28 + 20·log₁₀(d / r_gps)), with noise 0.8 dB. Satellite count follows C/N0; fewer than 4 means no fix. Position σ 2.5 m and velocity σ 0.1 m/s, scaled by 10^((45 − C/N0)/20).
- **Scope:** 2-D at constant altitude.

**EKF** (`src/agents/navigation_recovery.py`):
- **State (8):** [pₓ, p_y, vₓ, v_y, ψ, b_ax, b_ay, b_g].
- **Prediction:** at 10 Hz. ψ += (ω − b_g)·dt; a = R(ψ)(f − b_a); v += a·dt; p += v·dt + ½·a·dt². The Jacobian F handles the non-linearity in R(ψ).
- **Update:** GPS position and velocity at 1 Hz, Joseph form.
- **Modes:**

  | Mode | Condition |
  |---|---|
  | INS ONLY | No fix, fewer than 4 satellites, or C/N0 < 28 dB-Hz |
  | GPS DEGRADED | C/N0 < 35 dB-Hz, 3 dB hysteresis |

- **Integrity:** a χ²(4 dof) innovation gate at 18.47, tightened to 13.28 when Agent 1 alarms. GPS is trusted again after 3 good fixes, and 5 rejections of a healthy GPS re-initialise the filter.
- **Recommendation:** "hold position / return to base" when the 95% bound exceeds 150 m.
- **Truth is never given to the agent.**

**Tests:**
- `tests/test_navigation.py`: 6 tests, including noise-free tracking, the 60 s outage, jump rejection, and NEES = 2.03 over 30 seeds.
- `tests/test_simulation.py`: GPS-denied corridor, and independence between runs.

**Evaluation** (`scripts/evaluate_navigation.py` → `results/navigation/`, 50 seeds per cell, 120 km/h). End-of-outage error, straight path:

| Outage | EKF mean | EKF p95 | Naive DR mean | Last-fix hold |
|---|---:|---:|---:|---:|
| 30 s | 2.9 m | 4.9 m | 16 m | 1,000 m |
| 60 s | 9.3 m | 16.5 m | 68 m | 2,000 m |
| 120 s | 38 m | 67 m | 275 m | 4,000 m |
| 180 s | 90 m | 154 m | 623 m | 6,000 m |

- Turning paths give similar results.
- The 95% bound held in 96–100% of runs. Mean NEES was 1.9–2.5 against an ideal of 2, so the filter is slightly optimistic on long outages.
- Recovery to under 10 m takes about 2 s.

**Known limitations:**
- 2-D only.
- Simulated sensors with assumed parameters.
- No GPS spoofing model.
- No barometer or magnetometer aiding.

---

## Agent 3 — Communication Recovery Agent

**Status: v1 implemented and tested (2026-11-20) at 915 MHz. Full details are in README.md under "Agent 3". Key decisions: link model `src/simulation/link915.py`; agent `src/agents/communication_recovery.py`; spec thresholds taken from the FYP-I Progress Report p.9; Agent 1 remains a JamShield Wi-Fi proxy (the user will request Agent 1 changes for 915 MHz if needed).**

### Responsibility

Maintain or restore communication between the UAV and Ground Control Station.

### Research Direction

When a jamming attack degrades the communication link, this agent evaluates communication conditions and recommends recovery actions.

Potential approaches:

- Communication link monitoring.
- Link quality assessment.
- Communication degradation detection.
- Channel or frequency switching in simulation.
- Adaptive transmission parameters.
- Communication link restoration.
- Secure communication mechanisms where appropriate.

### Potential Inputs

- RSSI.
- SINR.
- Packet loss.
- Packet retransmissions.
- Communication link status.
- Jammer Detection Agent output.
- Simulated channel conditions.

### Potential Outputs

- Communication link status.
- Link quality.
- Recovery recommendation.
- Recovery success/failure.
- Communication availability.

### Important

Do not assume frequency hopping, channel switching, encryption, or other techniques are already implemented.

Select techniques based on research requirements and simulation capabilities.

---

## Agent 4 — Decision and Coordination Agent

**Status: v1 implemented and tested (2026-12-07). Full details and evaluation are in README.md under "Agent 4".**
- **User decisions (2026-12-02):** Agent 4 actively flies the simulated UAV (HOLD = holding orbit, RTB steered on Agent 2's estimate); hold timeout 30 s, configurable per scenario; no battery model; hard safety rules first, then weighted severity; evaluated against 'always continue' and 'abort on alarm' baselines.
- **Files:** `src/agents/decision_coordination.py` (agent + baseline policies), `src/simulation/flight.py` (closed-loop flight), `scripts/evaluate_decision.py` → `results/decision/`, `tests/test_decision.py` (19 tests).
- **Rules (first match):** R1 RTB latching · R2 link lost + INS → RTB · R3 INS 95% bound > 150 m → RTB · R4 link lost / mitigations exhausted → HOLD, RTB after timeout · R5 GPS lost/degraded → continue on INS · R6 link degraded → continue (comm recovery) · R7 Agent 1 alarm only → continue, monitor · R8 continue. Severity score S = 0.45·link + 0.35·nav + 0.20·threat (LOW < 0.30 ≤ MEDIUM < 0.60 ≤ HIGH); weights set severity, rules set the action.
- **Result (13 presets × 5 seeds):** missions completed 69% (always-continue 100%, abort-on-alarm 8%); unsafe exposure 0.09 s mean (always-continue 30.7 s); unnecessary aborts 17% (abort-on-alarm 62%); RTB reached base 100%, mean miss 3.1 m; reaction 0 s.

### Responsibility

Coordinate the outputs of the specialized agents and determine an appropriate UAV recovery response.

This agent acts as the coordination layer of the multi-agent system.

### Inputs

- Jammer Detection Agent output.
- Navigation Recovery Agent output.
- Communication Recovery Agent output.
- UAV mission status.
- Simulated system conditions.

### Possible Decisions

- Continue Mission.
- Continue with Communication Recovery.
- Continue with Navigation Recovery.
- Enter Safe Hover.
- Return to Base.
- Activate Recovery Procedure.

### Output

A coordinated decision and explanation of the selected recovery response.

### Important

The decision-making approach has not yet been finalized.

Possible approaches include rule-based decision-making or a more advanced decision model.

Do not introduce reinforcement learning unless it is justified and aligned with the approved project requirements.

---

# 5. Overall System Workflow

The intended workflow is:

1. UAV communication operates under normal conditions.
2. A jamming attack is introduced in the simulation.
3. Communication metrics begin to change.
4. The Jammer Detection Agent analyzes the communication data.
5. If an attack is detected, the multi-agent recovery process is activated.
6. The Navigation Recovery Agent evaluates navigation availability.
7. The Communication Recovery Agent evaluates communication recovery options.
8. The Decision and Coordination Agent combines the agent outputs.
9. The system selects an appropriate recovery response.
10. The simulation evaluates whether communication and mission objectives can be maintained or restored.

**High-level workflow:**

Jamming Attack → AI Multi-Agent System Activated → Recovery / Success

The system must also handle benign conditions without unnecessarily activating recovery procedures.

---

# 6. Dataset — JamShield

The initial development of Agent 1 uses the JamShield dataset.

## Dataset Summary

| Property | Value |
|---|---:|
| CSV files | 20 |
| Total samples | 92,486 |
| Total columns per CSV | 40 |
| Model features | 37 |
| Benign samples | 29,896 |
| Attack samples | 62,590 |
| Missing cells in initial audit | 0 |
| Exact duplicates in initial audit | 0 |

### Target Variable

`attack`

Label interpretation:

- `0` = Benign
- `1` = Jamming Attack

### Excluded Columns

- `sample`: sequential identifier.
- `station`: station identifier.
- `attack`: target variable.

These columns must not be used as model input features.

### Scenario Metadata

The dataset loader adds:

`_source_file`

This identifies the CSV file from which each sample originated.

It is used for scenario-aware evaluation and must never be passed to the machine learning model as a predictive feature.

## Dataset Files

### Benign Scenarios

- `data_benign_1.csv`
- `data_benign_2.csv`
- `data_benign_3.csv`
- `data_benign_4.csv`

### Constant Jamming

- `constant_jammer_gaussian_10db.csv`
- `constant_jammer_gaussian_20db.csv`
- `constant_jammer_gaussian_25db.csv`
- `constant_jammer_gaussian_dynamic_gain.csv`
- `constant_jammer_pulse_20db.csv`
- `constant_jammer_triangle_20db.csv`

### Random Jamming

- `random_jammer_cos_dynamic_gain.csv`
- `random_jammer_gaussian_NLOS.csv`
- `random_jammer_pulse_dynamic_gain.csv`
- `random_jammer_saw_tooth_dynamic_gain.csv`
- `random_jammer_triangle_dynamic_gain.csv`

### Reactive Jamming

- `reactive_jammer_cos_NLOS.csv`
- `reactive_jammer_gaussian_additional_end_devices.csv`
- `reactive_jammer_gaussian_LOS.csv`
- `reactive_jammer_square_NLOS.csv`
- `reactive_jammer_triangle_NLOS.csv`

## Dataset Features

The current loader identifies 37 numeric features:

### Transmission Features

- `tx_total_pkts`
- `tx_total_bytes`
- `tx_ucast_pkts`
- `tx_ucast_bytes`
- `tx_mcast_bcast_pkts`
- `tx_mcast_bcast_bytes`
- `tx_failures`

### Reception Features

- `rx_data_pkts`
- `rx_data_bytes`
- `rx_ucast_pkts`
- `rx_ucast_bytes`
- `rx_mcast_bcast_pkts`
- `rx_mcast_bcast_bytes`
- `rx_decrypt_succeeds`

### Retransmission Features

- `tx_data_pkts_retried`
- `tx_total_pkts_sent`
- `tx_pkts_retries`
- `tx_pkts_retry_exhausted`
- `rx_total_pkts_retried`

### Transmission Rate Features

- `rate_last_tx_pkt_min`
- `rate_last_tx_pkt_max`

### RSSI Features

- `per_antenna_rssi_last_rx_data_frame_1`
- `per_antenna_rssi_last_rx_data_frame_2`
- `per_antenna_rssi_last_rx_data_frame_3`
- `per_antenna_rssi_last_rx_data_frame_4`

### Average RSSI Features

- `per_antenna_avg_rssi_rx_data_frames_1`
- `per_antenna_avg_rssi_rx_data_frames_2`
- `per_antenna_avg_rssi_rx_data_frames_3`
- `per_antenna_avg_rssi_rx_data_frames_4`

### Noise Floor Features

- `per_antenna_noise_floor_1`
- `per_antenna_noise_floor_2`
- `per_antenna_noise_floor_3`
- `per_antenna_noise_floor_4`

### SINR Features

- `sinr_per_antenna_1`
- `sinr_per_antenna_2`
- `sinr_per_antenna_3`
- `sinr_per_antenna_4`

---

# 7. Technology Stack

## Currently Used

- Python 3.12.3
- pandas
- NumPy
- scikit-learn
- Random Forest
- Joblib
- VS Code
- PowerShell
- Git and GitHub

## Potential Future Technologies

Depending on project requirements:

- XGBoost.
- Gymnasium.
- PyTorch.
- Reinforcement Learning.
- FastAPI.
- Matplotlib.
- Seaborn.
- Streamlit or a separate frontend framework.

These are potential technologies, not confirmed implementations.

Do not add unnecessary dependencies.

---

# 8. Current Repository Structure

The current project structure is approximately:

```text
FYPUAVsSRC/
│
├── data/
│   ├── data_benign_1.csv
│   ├── data_benign_2.csv
│   ├── data_benign_3.csv
│   ├── data_benign_4.csv
│   ├── constant_jammer_*.csv
│   ├── random_jammer_*.csv
│   └── reactive_jammer_*.csv
│
├── docs/
│
├── scripts/
│   └── validate_jamshield.py
│
├── src/
│   ├── agents/
│   │   ├── jammer_detection.py
│   │   ├── navigation_recovery.py
│   │   ├── communication_recovery.py
│   │   └── decision_coordination.py
│   │
│   ├── backend/
│   │
│   ├── simulation/
│   │
│   └── utils/
│       └── dataset_loader.py
│
├── models/
│   └── jammer_detection_rf.joblib
│
├── results/
│   └── jammer_detection/
│       └── scenario_fold_results.csv
│
├── venv/
│
├── datasetevaluation.ipynb
├── requirements.txt
├── README.md
└── CLAUDE.md
```

Some folders and files may still be empty.

Claude Code must inspect the actual repository before making assumptions about its contents.

Do not delete, rename, or reorganize existing files without approval.

---

# 9. Dataset Loader Implementation

File:

`src/utils/dataset_loader.py`

Current implementation:

```python
from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"

TARGET_COLUMN = "attack"
EXCLUDED_COLUMNS = ["sample", "station", TARGET_COLUMN]


def load_dataset():
    """Load and combine all JamShield CSV files."""

    files = sorted(DATA_DIR.glob("*.csv"))

    if not files:
        raise FileNotFoundError(f"No CSV files found in {DATA_DIR}")

    frames = []

    for file in files:
        df = pd.read_csv(file)

        if TARGET_COLUMN not in df.columns:
            raise ValueError(f"Missing '{TARGET_COLUMN}' in {file.name}")

        df["_source_file"] = file.name
        frames.append(df)

    data = pd.concat(frames, ignore_index=True)

    if data[TARGET_COLUMN].isna().any():
        raise ValueError("Missing target labels found.")

    if set(data[TARGET_COLUMN].unique()) != {0, 1}:
        raise ValueError("Expected attack labels: 0 and 1.")

    feature_columns = [
        column
        for column in data.columns
        if column not in EXCLUDED_COLUMNS + ["_source_file"]
    ]

    X = data[feature_columns].apply(pd.to_numeric, errors="raise")
    y = data[TARGET_COLUMN].astype(int)
    sources = data["_source_file"]

    return X, y, sources


if __name__ == "__main__":

    X, y, sources = load_dataset()

    print("Dataset loaded successfully.")
    print("Samples:", len(X))
    print("Features:", len(X.columns))
    print(y.value_counts().sort_index())
    print("Source files:", sources.nunique())
```

This loader has already been executed successfully.

Do not change its behavior without a technical reason.

---

# 10. Current Agent 1 Implementation

File:

`src/agents/jammer_detection.py`

The current implementation includes:

1. Loading the JamShield dataset.
2. Random 80/20 stratified train/test split.
3. Random Forest training.
4. Baseline classification metrics.
5. Scenario-aware evaluation.
6. Saving the baseline model.

### Random Forest Configuration

```python
RandomForestClassifier(
    n_estimators=200,
    random_state=42,
    class_weight="balanced",
    n_jobs=-1
)
```

Scenario-aware evaluation currently uses:

```python
RandomForestClassifier(
    n_estimators=100,
    random_state=42,
    class_weight="balanced",
    n_jobs=-1
)
```

---

# 11. Current Experimental Results

## Experiment 1 — Random 80/20 Split

The first evaluation completed successfully.

| Metric | Result |
|---|---:|
| Accuracy | 1.0000 |
| Precision | 1.0000 |
| Recall | 1.0000 |
| F1-score | 1.0000 |
| False Alarm Rate | 0.0000 |

Training samples: 73,988

Testing samples: 18,498

The result is excellent but must not be interpreted as proof of generalization to unseen scenarios.

The random split distributes samples from the same source CSV files across training and testing.

Therefore, both sets contain observations from familiar source scenarios.

## Experiment 2 — Scenario-Aware Evaluation

This evaluation has also completed successfully.

The dataset contains:

- 4 benign-only CSV files.
- 16 attack-only CSV files.

Each evaluation holds out:

- One complete benign CSV file.
- One complete attack CSV file.

Training uses the remaining 18 files.

Total combinations:

4 × 16 = 64.

### Mean Results Across 64 Combinations

| Metric | Mean |
|---|---:|
| Accuracy | 0.4072 |
| Precision | 0.4017 |
| Recall | 0.9779 |
| F1-score | 0.5476 |
| False Alarm Rate | 0.9584 |

### Standard Deviations

| Metric | Standard Deviation |
|---|---:|
| Accuracy | 0.1774 |
| Precision | 0.1719 |
| Recall | 0.0698 |
| F1-score | 0.1803 |
| False Alarm Rate | 0.0713 |

These are unweighted averages of fold-level metrics, not pooled sample-level metrics.

The 64 evaluations have overlapping training sets and must not be described as 64 statistically independent experiments.

**Reproducibility note (2026-11-14):** these results reproduce exactly (64/64 folds identical) when run with the project `venv` (scikit-learn 1.9.1). The system-wide Python has scikit-learn 1.8.0 and gives slightly different trees (29/64 folds differ). Always run with `venv\Scripts\python.exe`.

### Benign Scenario Results

| Benign file | Mean accuracy | Mean false alarm rate |
|---|---:|---:|
| data_benign_1.csv | 0.1936 | 0.9979 |
| data_benign_2.csv | 0.5320 | 0.9940 |
| data_benign_3.csv | 0.5861 | 0.8416 |
| data_benign_4.csv | 0.3171 | 1.0000 |

### Interpretation

The current Random Forest baseline performs perfectly on the random split but has poor generalization on held-out source files.

The high false alarm rates indicate that many benign observations are being incorrectly classified as jamming attacks.

A likely explanation is a difference in feature distributions between benign source files.

This is a hypothesis that requires further investigation.

Do not immediately assume that the algorithm itself is the problem.

## Experiment 3 — Diagnosis of the Distribution Shift (Executed, 2026-11-14)

Script: `scripts/diagnose_feature_shift.py` → `results/jammer_detection/diagnostics/`

Findings (all measured):

1. **The 18 `tx_*`/`rx_*` features are cumulative counters.** They never decrease within a station. `tx_mcast_bcast_pkts/bytes` are counters for the whole access point and are the largest differences between benign files (standardized mean difference 0.9–1.3). The cumulative counters hold 38.6% of the baseline model's feature importance.
2. **The files come from two recording setups.** benign_1/2 and the constant jammers have about 265M multicast bytes and RSSI around −70 dBm. benign_3/4 and the random/reactive jammers have about 475M and around −55 dBm. The baseline model learns the session, not the jamming.
3. **Noise floor is the physically meaningful signal.** Benign files are ≤ −89 dBm in 98–100% of rows. Constant jammers raise it to between −75 and −82 dBm.
4. **Label noise.** Labels are per file. In random/reactive attack files, 15–83% of rows have a benign-level noise floor (the jammer is probably inactive). See `diagnostics/label_noise.csv`. This is a dataset limitation; the data has not been relabelled.
5. Data structure: rows cycle through stations (each station in time order). There is no timestamp, so rates per second cannot be computed.

## Experiment 4 — Feature Sets and False-Alarm Remedies (Executed, 2026-11-14)

Script: `src/agents/jammer_detection_experiments.py` → `results/jammer_detection/experiments/`. Same 64-pair protocol and RF settings as Experiment 2, scikit-learn 1.9.1. Feature code: `src/utils/feature_engineering.py`.

| Experiment | Features | Mean accuracy | Mean recall | Mean F1 | Mean FAR | Pooled FAR |
|---|---:|---:|---:|---:|---:|---:|
| baseline_37 (= Experiment 2) | 37 | 0.4072 | 0.9779 | 0.5476 | 0.9584 | 0.9799 |
| physical (noise, SINR, RSSI, rate) | 18 | 0.6685 | 0.9571 | 0.6655 | 0.5206 | 0.5224 |
| physical_ratios (+ Δretry/Δfailure ratios) | 22 | 0.6588 | 0.9566 | 0.6600 | 0.5327 | 0.5447 |
| noise_only | 4 | 0.9109 | 0.8668 | 0.8716 | 0.0708 | 0.0530 |
| noise_agg (mean/max/min/spread across antennas) | 4 | 0.8774 | 0.8352 | 0.8168 | 0.1019 | 0.1038 |
| noise_smoothed (causal rolling mean over 5 polls) | 8 | 0.9001 | 0.8719 | 0.8586 | 0.0939 | 0.0720 |
| **noise_only_filtered (selected)** | 4 | **0.9135** | 0.8120 | **0.8724** | **0.0327** | **0.0132** |
| noise_smoothed_filtered | 8 | 0.9141 | 0.8234 | 0.8769 | 0.0408 | 0.0167 |
| noise_rule (threshold rule, no ML) | 4 | 0.9112 | 0.8101 | 0.8701 | 0.0357 | 0.0144 |

"Filtered" = attack-labelled TRAINING rows with a benign-level mean noise floor (≤ 99th percentile of benign training rows, computed per fold from training data only) are excluded from training. Test labels are never changed.

Interpretation:
- Removing session-specific features cuts the false alarm rate from 95.8% to 3.3%. The baseline failure came from the features, not from Random Forest.
- RSSI, SINR and TX rate are also session-dependent (physical: FAR 52%).
- Ratio, aggregate and smoothing features did not reduce false alarms.
- A simple noise-floor threshold rule performs about as well as the filtered RF. This is an honest reference result.
- Remaining false alarms are concentrated in data_benign_2 (FAR 0.13), whose noise floor sits 1–2 dB higher on antennas 3/4.
- Of the attack rows the selected configuration misses, 98.2% have a benign-level noise floor. On attack rows with a raised noise floor it detects 99.6%. (This split uses the same noise threshold, so it supports the label-noise explanation but does not independently prove it.)
- `threshold_curve.csv` shows the FAR/recall trade-off across probability thresholds. It is descriptive only; no threshold was tuned on test data.

Earlier outputs from a scikit-learn 1.8.0 run are archived in `results/jammer_detection/experiments/archive_sklearn_1.8.0/`.

---

# 12. Current Development Checkpoint

**Current phase: Agent 1 — Jammer Detection Development and Validation.**

Completed:

- Project setup.
- Python environment setup.
- JamShield dataset integration.
- Dataset validation.
- Dataset loader implementation.
- Feature inspection.
- Random Forest baseline implementation.
- Random 80/20 evaluation.
- Model artifact saved.
- Scenario-aware evaluation implemented.
- All 64 scenario pairings executed.
- Fold-level results saved.

### Current Model Artifact

```text
models/jammer_detection_rf.joblib
```

This is the model trained using the random 80/20 split implementation's training data.

### Scenario Evaluation Results

```text
results/jammer_detection/scenario_fold_results.csv
```

### Agent 1 v1 (Implemented and tested, 2026-11-14)

File: `src/agents/jammer_detection_agent.py`

Model artifact (new file; the baseline model is preserved):

```text
models/jammer_detection_rf_noise_v1.joblib
```

- Configuration: `noise_only_filtered` (Experiment 4). 4 noise-floor features, RF with 100 trees, seed 42, `class_weight="balanced"`, decision threshold 0.5.
- Trained on all 20 files (80,947 rows after removing 11,539 benign-level attack rows from training; filter threshold −89.5 dBm).
- Held-out performance estimate (Experiment 4): mean FAR 0.0327, recall 0.8120, F1 0.8724, accuracy 0.9135.
- Interface: `JammerDetectionAgent.load().assess(observation) -> dict` with `attack_detected`, `predicted_class`, `attack_probability`, `benign_probability`, `confidence`, `inference_ms`. `assess_batch(DataFrame)` returns the same fields per row.
- Inference: about 19 ms per single observation after warm-up (single-threaded); the first call takes about 120 ms.
- Known limitations: recall is limited by per-file label noise (intermittent jammers); data_benign_2 still produces about 13% false alarms in held-out evaluation; noise floor is the only feature, so jammers that do not raise the noise floor would not be detected.

User decision (2026-11-14): multi-model comparison (Stage 3) is skipped for now; Random Forest is kept.

### Previous Immediate Next Task (completed — see Experiments 3 and 4)

Investigate why benign source files are being misclassified as jamming attacks.

A diagnostic command has been prepared to compare the standardized mean differences of benign features across the four benign CSV files.

Run it before making any model changes:

```powershell
@'
from pathlib import Path
import pandas as pd

data_dir = Path("data")
files = sorted(data_dir.glob("data_benign_*.csv"))

frames = {}

for file in files:
    df = pd.read_csv(file)

    frames[file.name] = df.drop(
        columns=["sample", "station", "attack"],
        errors="ignore"
    )

all_benign = pd.concat(frames.values(), ignore_index=True)

feature_std = all_benign.std().replace(0, float("nan"))

for filename, df in frames.items():

    print(f"\n========== {filename} ==========")

    difference = (
        (df.mean() - all_benign.mean()) / feature_std
    ).abs()

    print(
        difference.sort_values(ascending=False)
        .head(10)
        .round(3)
        .to_string()
    )
'@ | python -
```

This diagnostic has been executed (2026-11-14). It is reproduced by `scripts/diagnose_feature_shift.py`.

Use its output to investigate the benign feature distributions.

---

# 13. Research and Model Improvement Strategy

Do not blindly change the model to obtain higher accuracy.

Follow a controlled experimental process.

## Stage 1 — Dataset Investigation

- Inspect benign feature distributions.
- Compare attack and benign feature distributions.
- Identify extreme values and unusual patterns.
- Investigate possible source-specific differences.
- Check whether the features are physically meaningful.
- Inspect class imbalance.
- Check for data leakage.
- Investigate whether observations are temporally correlated.

## Stage 2 — Feature Engineering

Consider only justified transformations, such as:

- Normalization or standardization.
- Feature selection.
- Relevant communication-quality indicators.
- Ratios involving transmission failures and packet retries.
- Additional validated RSSI/SINR-derived features.

Do not introduce arbitrary features.

Do not use `_source_file` as a model input.

Do not use `sample`, `station`, or `attack` as predictive features.

## Stage 3 — Model Comparison

After establishing a reliable evaluation pipeline, compare:

- Random Forest.
- XGBoost, if installed and justified.
- Other appropriate classification algorithms.

Use the same evaluation methodology for fair comparisons.

## Stage 4 — Evaluation

Evaluate:

- Accuracy.
- Precision.
- Recall.
- F1-score.
- False Alarm Rate.
- Confusion Matrix.
- Inference time.
- Scenario-wise performance.

Prioritize reducing false alarms without sacrificing attack detection.

## Stage 5 — Final Model

Only select a final model after evaluating its performance and generalization.

Save the final model separately if necessary.

Preserve the original baseline model and its results for comparison.

---

# 14. Simulation Development Plan

After Agent 1 has been sufficiently investigated and validated, proceed with the remaining agents.

Potential simulation components:

1. UAV state representation.
2. Ground Control Station.
3. Communication channel.
4. Normal communication conditions.
5. Constant jamming scenarios.
6. Random jamming scenarios.
7. Reactive jamming scenarios.
8. Communication degradation.
9. GPS/GNSS disruption where supported by the simulation design.
10. Agent activation.
11. Recovery actions.
12. Mission status.
13. Performance measurement.

A Gymnasium-based environment may be considered if the research requirements justify it.

Possible reinforcement learning methods include PPO or DQN, but neither is currently confirmed as mandatory.

Begin with a simple, testable simulation before adding unnecessary complexity.

---

# 15. Integration Strategy

The four agents should communicate through clearly defined interfaces.

A possible conceptual structure:

```text
                UAV SIMULATION
                      |
                      v
             Communication Metrics
                      |
                      v
             JAMMER DETECTION AGENT
                      |
                      v
               Attack Status
                      |
          +-----------+-----------+
          |                       |
          v                       v
 NAVIGATION RECOVERY       COMMUNICATION RECOVERY
          |                       |
          +-----------+-----------+
                      |
                      v
           DECISION & COORDINATION
                      |
                      v
               RECOVERY ACTION
                      |
                      v
              UAV SIMULATION
                      |
                      v
               EVALUATION
```

Use clearly defined input/output schemas.

Potential technologies for the integration layer include Python interfaces and FastAPI, if needed.

Do not build the frontend before the backend and agent interfaces are stable.

---

# 16. Project Evaluation Metrics

The final system should be evaluated at both individual-agent and integrated-system levels.

## Jammer Detection

- Accuracy.
- Precision.
- Recall.
- F1-score.
- False Alarm Rate.
- Detection latency.

## Navigation Recovery

- Position estimation error.
- Navigation availability.
- Recovery time.
- Navigation continuity.

## Communication Recovery

- Packet delivery ratio.
- Packet loss rate.
- Throughput.
- Communication availability.
- Recovery time.
- Link quality.

## Decision and Coordination

- Decision accuracy or appropriateness.
- Decision latency.
- Recovery success rate.
- Mission continuity.

## Overall System

- Attack detection performance.
- Communication recovery success.
- Mission completion rate.
- System response time.
- Robustness under different jamming scenarios.

Only report metrics that the implemented simulation can actually measure.

---

# 17. Development Roadmap

| Phase | Task | Status |
|---|---|---|
| 1 | Project environment setup | Completed |
| 2 | JamShield dataset validation | Completed |
| 3 | Dataset loader | Completed |
| 4 | Agent 1 Random Forest baseline | Executed |
| 5 | Scenario-aware evaluation | Executed |
| 6 | Investigate distribution shift | Completed (Experiment 3) |
| 7 | Improve and validate Agent 1 | Implemented and tested (v1, Experiment 4) |
| 8 | Navigation Recovery Agent | Implemented and tested (v1 GPS/INS EKF, 2026-11-14) |
| 9 | Communication Recovery Agent | Implemented and tested (v1, 915 MHz link, 2026-11-20) |
| 10 | Decision and Coordination Agent | Implemented and tested (v1, rules + weighted severity, closed-loop hold / RTB, 2026-12-07) |
| 11 | Simulation environment | Implemented (2026-11-14): `src/simulation/`; scenario-driven replay of JamShield rows (map and timeline modes); tested |
| 12 | Multi-agent integration | Implemented: `src/orchestration/` (adapter interface + orchestrator). All four agents live; Agent 4's flight command closes the loop through `src/simulation/flight.py` |
| 13 | System evaluation | Pending |
| 14 | Dashboard/frontend integration | Implemented (2026-11-14): operations console (`src/backend/app.py` + `frontend/`, dark C2 style, scenario builder, after-action report) and Streamlit research dashboard (`dashboard/`). All four agents shown; Agent 4 decision panel, hold orbit / RTB track on the map, decision timeline lane, decision section in the after-action report (2026-12-07) |

### Operations console notes (2026-11-14)
- Run: `venv\Scripts\python.exe -m src.backend.app` → http://localhost:8000. Tests: `tests/test_simulation.py`, `tests/test_backend.py`.
- **User decisions:** Agents 2–4 shown **OFFLINE** until properly built (no placeholder logic); custom web app (FastAPI + vanilla JS, no build step); scenario builder supports **both** map and timeline modes.
- **Adding a real agent later** (Agent 2 is done this way: `NavigationRecoveryAdapter`, which uses `spawn()` to give each run fresh filter state): implement an `AgentAdapter` subclass in `src/orchestration/agents.py` (`step(context) -> dict`) and replace its `OfflineAgent` in `default_agents()`. The console, engine and orchestrator need no other change. Agent 4 was added the same way (`DecisionCoordinationAdapter`); its output is the decision panel (no separate card on the board).
- **Modelling choices (state them in reports):** notional km grid; link data = replayed JamShield rows (not RF propagation); jamming recordings start at a seeded random row unless `start_row` is set, because recordings begin before the jammer activates (e.g. reactive triangle NLOS idle for the first 935 rows).
- Agent 1 runs in the console through a fast path that averages the per-tree probabilities directly. It is identical to `predict_proba` (verified on all rows; test `test_fast_agent1_path_matches_assess`) and takes about 4.5 ms per poll, against about 70 ms through `assess()`.
| 15 | Research paper and final documentation | Pending |

---

# 18. Important Development Rules for Claude Code

Follow these rules throughout the project.

## Rule 1 — Understand Before Modifying

Before changing code:

- Inspect the existing repository.
- Read the relevant Python files.
- Understand the current implementation.
- Identify dependencies.
- Explain the proposed modification.

Do not assume files are empty or completed without inspecting them.

## Rule 2 — Incremental Development

Implement one manageable task at a time.

Do not generate the entire project in one operation.

Do not build all four agents simultaneously.

## Rule 3 — Preserve Existing Work

Never delete or overwrite:

- Original JamShield CSV files.
- Existing evaluation results.
- Existing trained models.
- Existing project documentation.
- Existing source files.

Create backups or new result filenames when necessary.

## Rule 4 — Explain Before Coding

Before implementing a significant change, explain:

1. What problem it addresses.
2. Why the change is needed.
3. How it works.
4. Which files will be modified.
5. How it will be tested.

## Rule 5 — No Fabricated Results

Never claim that:

- A model has been trained when it has not.
- A simulation has succeeded when it has not run.
- An agent is complete without verification.
- Evaluation metrics exist without actual execution.
- A research claim is supported without evidence.

## Rule 6 — Maintain Reproducibility

Use:

- Fixed random seeds where appropriate.
- Consistent train/test methodologies.
- Saved evaluation results.
- Documented model parameters.
- Versioned experimental outputs.

## Rule 7 — Avoid Data Leakage

Never include target labels or inappropriate identifiers in predictive features.

Keep source metadata separate from model inputs.

Ensure that evaluation methodology reflects the research question.

## Rule 8 — Do Not Overengineer

Use simple and explainable solutions where possible.

Do not introduce:
- LLM-based chat agents.
- Unnecessary microservices.
- Unnecessary databases.
- Unnecessary APIs.
- Unnecessary cloud infrastructure.
- Reinforcement learning without a justified requirement.

The agents are specialized software components, not conversational AI chatbots.

## Rule 9 — Test Every Change

After modifications:

- Run the relevant Python module.
- Check the terminal output.
- Verify generated files.
- Check for errors.
- Confirm the expected behavior.

## Rule 10 — Keep Documentation Updated

Update README.md and relevant documentation when actual implementation changes.

Distinguish between:
- Implemented.
- Tested.
- Planned.
- Proposed.
- Under investigation.

Never document proposed functionality as completed.

---

# 19. How Claude Code Should Start

When this document is first loaded, do not immediately rewrite or refactor the repository.

First:

1. Inspect the repository structure.
2. Read `README.md`.
3. Read `src/utils/dataset_loader.py`.
4. Read `src/agents/jammer_detection.py`.
5. Inspect the existing results directory.
6. Confirm that the current model and scenario evaluation artifacts exist.
7. Check the Python environment and dependencies.

Then provide a concise project status report.

## Immediate Task

The immediate task is:

**Investigate the poor scenario-aware performance of the Jammer Detection Agent.**

The observed issue:

- Random split accuracy: 100%.
- Scenario-aware mean accuracy: 40.72%.
- Scenario-aware mean recall: 97.79%.
- Scenario-aware mean false alarm rate: 95.84%.

Start by examining the four benign source files and their feature distributions.

Do not immediately replace Random Forest.

Do not modify the original dataset.

Do not discard the existing experimental results.

Explain the diagnostic findings before recommending a model improvement.

---

# 20. Final Project Direction

The ultimate goal is a functioning, simulation-based Multi-Agent Anti-Jamming System for UAV Communication.

The system should demonstrate:

1. Detection of RF jamming attacks.
2. Assessment of navigation disruption.
3. Communication recovery.
4. Coordinated decision-making.
5. UAV recovery under simulated attack conditions.
6. Quantitative evaluation of the complete system.

All implementations must be supported by actual code, reproducible experiments, and documented results.

**Development must remain incremental, technically justified, measurable, and aligned with the FYP research objectives.**
