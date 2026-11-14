"""Agent 1 - Jammer Detection Agent (final configuration, v1).

Configuration selected from the scenario-aware experiments
(results/jammer_detection/experiments/summary.csv, experiment
"noise_only_filtered"):

  * Features: the 4 per-antenna noise-floor measurements. The cumulative
    tx_/rx_ counters identify the recording session and were dropped. RSSI,
    SINR and TX rate also differ between sessions.
  * Model: Random Forest (100 trees, seed 42, class_weight="balanced"),
    the same settings as the evaluated configuration.
  * Training filter: attack-labelled rows whose mean noise floor is at benign
    level (<= 99th percentile of benign rows) are left out of TRAINING only.
    They are most likely recorded while an intermittent jammer was inactive.
    The dataset files are not modified.
  * Decision threshold: 0.5 (not tuned on test data).

Scenario-aware performance (64 held-out file pairs, fold mean): FAR 0.0327,
recall 0.8120, F1 0.8724, accuracy 0.9135. The final model below is trained
on all 20 files, so its quality is estimated by those held-out results, not
by its training data.

Usage (from the repository root, with the project venv):
  venv\\Scripts\\python.exe -m src.agents.jammer_detection_agent      # train + save + demo

  from src.agents.jammer_detection_agent import JammerDetectionAgent
  agent = JammerDetectionAgent.load()
  report = agent.assess({"per_antenna_noise_floor_1": -78, ...})
"""

import time
from datetime import date
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier

from src.utils.feature_engineering import (
    NOISE_FLOOR,
    SOURCE_COLUMN,
    benign_like_noise_threshold,
    load_raw_dataset,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_PATH = PROJECT_ROOT / "models" / "jammer_detection_rf_noise_v1.joblib"

RANDOM_STATE = 42
DECISION_THRESHOLD = 0.5
CLASS_NAMES = {0: "Benign", 1: "Jamming Attack"}

EVALUATION_REFERENCE = {
    "protocol": "64 held-out (benign file, attack file) pairs",
    "experiment": "noise_only_filtered",
    "results_file": "results/jammer_detection/experiments/scenario_fold_results_noise_only_filtered.csv",
    "mean_false_alarm_rate": 0.0327,
    "mean_recall": 0.8120,
    "mean_f1_score": 0.8724,
    "mean_accuracy": 0.9135,
    "pooled_false_alarm_rate": 0.0132,
    "pooled_recall": 0.8238,
}


def train_final_model(save_path=MODEL_PATH):
    """Train the v1 detector on all files and save it to a NEW file."""
    if save_path.exists():
        raise FileExistsError(
            f"{save_path} already exists. Use a new filename instead of overwriting it."
        )

    raw = load_raw_dataset()
    X = raw[NOISE_FLOOR]
    y = raw["attack"].astype(int)
    noise_mean = X.mean(axis=1)

    filter_threshold = benign_like_noise_threshold(noise_mean, y)
    keep = ~(y.eq(1) & noise_mean.le(filter_threshold))

    model = RandomForestClassifier(
        n_estimators=100,
        random_state=RANDOM_STATE,
        class_weight="balanced",
        n_jobs=-1,
    )
    model.fit(X[keep], y[keep])

    artifact = {
        "model": model,
        "feature_columns": NOISE_FLOOR,
        "decision_threshold": DECISION_THRESHOLD,
        "target_mapping": CLASS_NAMES,
        "training": {
            "date": date.today().isoformat(),
            "scikit_learn_version": sklearn.__version__,
            "source_files": int(raw[SOURCE_COLUMN].nunique()),
            "rows_total": int(len(raw)),
            "rows_used": int(keep.sum()),
            "attack_rows_filtered_out": int((~keep).sum()),
            "filter_noise_threshold_dbm": filter_threshold,
        },
        "evaluation": EVALUATION_REFERENCE,
    }

    save_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, save_path)
    return artifact


class JammerDetectionAgent:
    """Turns one or more communication observations into a detection report."""

    def __init__(self, artifact):
        self.model = artifact["model"]
        # Single-threaded inference: for one observation per poll, starting a
        # parallel worker pool costs far more (~130 ms) than the prediction.
        self.model.n_jobs = 1
        self.feature_columns = artifact["feature_columns"]
        self.threshold = artifact["decision_threshold"]
        self.class_names = artifact["target_mapping"]
        self.metadata = {k: artifact[k] for k in ("training", "evaluation")}

    @classmethod
    def load(cls, path=MODEL_PATH):
        return cls(joblib.load(path))

    def _features(self, observations):
        missing = [c for c in self.feature_columns if c not in observations]
        if missing:
            raise ValueError(f"Observation is missing required features: {missing}")
        return observations[self.feature_columns].apply(pd.to_numeric, errors="raise")

    def assess_batch(self, observations):
        """Assess a DataFrame of observations. Returns one report row per input row."""
        X = self._features(observations)

        start = time.perf_counter()
        attack_probability = self.model.predict_proba(X)[:, 1]
        elapsed_ms = 1000 * (time.perf_counter() - start)

        detected = attack_probability >= self.threshold
        return pd.DataFrame(
            {
                "attack_detected": detected,
                "predicted_class": np.where(detected, self.class_names[1], self.class_names[0]),
                "attack_probability": attack_probability,
                "benign_probability": 1 - attack_probability,
                "confidence": np.maximum(attack_probability, 1 - attack_probability),
                "inference_ms": elapsed_ms / len(X),
            },
            index=observations.index,
        )

    def assess(self, observation):
        """Assess one observation (dict or Series). Returns a plain dict."""
        report = self.assess_batch(pd.DataFrame([dict(observation)])).iloc[0]
        return {
            "attack_detected": bool(report["attack_detected"]),
            "predicted_class": str(report["predicted_class"]),
            "attack_probability": round(float(report["attack_probability"]), 4),
            "benign_probability": round(float(report["benign_probability"]), 4),
            "confidence": round(float(report["confidence"]), 4),
            "inference_ms": round(float(report["inference_ms"]), 3),
        }


def main():
    print("\n========== AGENT 1 - JAMMER DETECTION (v1) ==========\n")

    if MODEL_PATH.exists():
        print(f"[1] Using existing model: {MODEL_PATH}")
    else:
        print("[1] Training final model on all files (noise floor, filtered training)...")
        artifact = train_final_model()
        for key, value in artifact["training"].items():
            print(f"    {key}: {value}")
        print(f"    Saved to: {MODEL_PATH}")

    agent = JammerDetectionAgent.load()

    print("\n[2] Example single-observation reports")
    raw = load_raw_dataset()
    for file in ["data_benign_2.csv", "constant_jammer_gaussian_20db.csv"]:
        row = raw[raw[SOURCE_COLUMN] == file].iloc[100]
        print(f"    {file} (label={int(row['attack'])}): {agent.assess(row)}")

    print("\n[3] Detection rate per file (TRAINING data - sanity check only, NOT an evaluation)")
    reports = agent.assess_batch(raw)
    print(
        reports.groupby(raw[SOURCE_COLUMN])["attack_detected"]
        .mean()
        .round(3)
        .to_string()
    )

    print("\nHeld-out performance (the valid estimate):")
    for key, value in agent.metadata["evaluation"].items():
        print(f"    {key}: {value}")


if __name__ == "__main__":
    main()
