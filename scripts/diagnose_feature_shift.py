"""Agent 1 diagnostics: why does the jammer detector fail on unseen source files?

Read-only with respect to data/, models/ and existing results. All outputs go
to the NEW folder results/jammer_detection/diagnostics/:

  benign_smd.csv            standardised mean difference of each benign file
                            from all benign data (CLAUDE.md Section 12)
  file_profile.csv          per-file medians of key features, number of
                            stations, share of rows with benign-level noise floor
  baseline_importances.csv  feature importances of the saved baseline model
  feature_group_probe.csv   leave-one-benign-out FAR and leave-one-attack-out
                            recall for several feature groups
  label_noise.csv           per attack file and station: share of rows
                            whose noise floor looks benign

Run from the repository root:  python scripts/diagnose_feature_shift.py
"""

import sys
import time
import warnings
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.utils.dataset_loader import load_dataset  # noqa: E402
from src.utils.feature_engineering import (  # noqa: E402
    NOISE_FLOOR,
    SOURCE_COLUMN,
    STATION_COLUMN,
    cumulative_counter_columns,
    load_raw_dataset,
)

OUTPUT_DIR = PROJECT_ROOT / "results" / "jammer_detection" / "diagnostics"
MODEL_PATH = PROJECT_ROOT / "models" / "jammer_detection_rf.joblib"

RANDOM_STATE = 42
# Benign files have noise floor <= -89 dBm in 98-100% of rows.
BENIGN_NOISE_THRESHOLD = -89.0


def benign_smd(raw, features):
    """|mean(file) - mean(all benign)| / std(all benign), per benign file."""
    benign = raw[raw["attack"] == 0]
    overall_mean = benign[features].mean()
    overall_std = benign[features].std().replace(0, np.nan)

    table = {
        name: ((group[features].mean() - overall_mean) / overall_std).abs()
        for name, group in benign.groupby(SOURCE_COLUMN)
    }

    smd = pd.DataFrame(table)
    smd["max_smd"] = smd.max(axis=1)
    return smd.sort_values("max_smd", ascending=False).round(4)


def file_profile(raw):
    rows = []

    for name, d in raw.groupby(SOURCE_COLUMN):
        rows.append({
            "file": name,
            "label": int(d["attack"].iloc[0]),
            "rows": len(d),
            "stations": d[STATION_COLUMN].nunique(),
            "median_noise_floor_1": d["per_antenna_noise_floor_1"].median(),
            "median_sinr_1": d["sinr_per_antenna_1"].median(),
            "median_avg_rssi_1": d["per_antenna_avg_rssi_rx_data_frames_1"].median(),
            "median_rate_max": d["rate_last_tx_pkt_max"].median(),
            "median_tx_mcast_bcast_bytes": d["tx_mcast_bcast_bytes"].median(),
            "median_tx_total_pkts": d["tx_total_pkts"].median(),
            "benign_like_noise_share": (
                d["per_antenna_noise_floor_1"] <= BENIGN_NOISE_THRESHOLD
            ).mean(),
        })

    return pd.DataFrame(rows).round(4)


def baseline_importances(feature_columns):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        artifact = joblib.load(MODEL_PATH)

    for category in sorted({w.category.__name__ for w in caught}):
        print(
            f"  NOTE (model load): {category} raised "
            f"{sum(w.category.__name__ == category for w in caught)} times "
            "(model saved with a different scikit-learn version)."
        )

    importances = pd.Series(
        artifact["model"].feature_importances_,
        index=artifact["feature_columns"],
        name="importance",
    ).sort_values(ascending=False)

    return importances.round(6).to_frame()


def _fit_predict(X_train, y_train, X_test):
    model = RandomForestClassifier(
        n_estimators=100,
        random_state=RANDOM_STATE,
        class_weight="balanced",
        n_jobs=-1,
    )
    model.fit(X_train, y_train)
    return model.predict(X_test)


def feature_group_probe(X, y, sources, groups):
    """Leave-one-benign-out (FAR) and leave-one-attack-out (recall) per group."""
    benign_files = sorted(sources[y.eq(0)].unique())
    attack_files = sorted(sources[y.eq(1)].unique())

    rows = []

    for group_name, columns in groups.items():
        start = time.time()

        for held_out in benign_files + attack_files:
            test = sources.eq(held_out)
            predictions = _fit_predict(
                X.loc[~test, columns], y[~test], X.loc[test, columns]
            )
            is_benign = held_out in benign_files

            rows.append({
                "feature_group": group_name,
                "n_features": len(columns),
                "held_out_file": held_out,
                "held_out_label": 0 if is_benign else 1,
                "metric": "false_alarm_rate" if is_benign else "recall",
                "value": float(predictions.mean()),
            })

        summary = pd.DataFrame([r for r in rows if r["feature_group"] == group_name])
        print(
            f"  {group_name:24s} features={len(columns):2d} "
            f"mean FAR={summary.loc[summary.metric == 'false_alarm_rate', 'value'].mean():.3f} "
            f"mean recall={summary.loc[summary.metric == 'recall', 'value'].mean():.3f} "
            f"({time.time() - start:.0f}s)"
        )

    return pd.DataFrame(rows).round(4)


def label_noise(raw):
    attack = raw[raw["attack"] == 1]
    rows = []

    for (name, station), d in attack.groupby([SOURCE_COLUMN, STATION_COLUMN]):
        rows.append({
            "attack_file": name,
            "station": station,
            "rows": len(d),
            "benign_like_noise_share": (
                d["per_antenna_noise_floor_1"] <= BENIGN_NOISE_THRESHOLD
            ).mean(),
            "median_noise_floor_1": d["per_antenna_noise_floor_1"].median(),
        })

    per_station = pd.DataFrame(rows)

    per_file = (
        attack.assign(
            benign_like=attack["per_antenna_noise_floor_1"] <= BENIGN_NOISE_THRESHOLD
        )
        .groupby(SOURCE_COLUMN)["benign_like"]
        .mean()
        .rename("file_benign_like_noise_share")
    )

    per_station = per_station.merge(
        per_file, left_on="attack_file", right_index=True
    )

    return per_station.sort_values(
        ["file_benign_like_noise_share", "attack_file"], ascending=[False, True]
    ).round(4)


def main():
    print("\n========== AGENT 1 FEATURE-SHIFT DIAGNOSTICS ==========\n")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    raw = load_raw_dataset()
    X, y, sources = load_dataset()
    features = list(X.columns)
    cumulative = cumulative_counter_columns(raw)

    print("[1] Benign standardised mean differences")
    smd = benign_smd(raw, features)
    smd.to_csv(OUTPUT_DIR / "benign_smd.csv", index_label="feature")
    print(smd.head(8).to_string())

    print("\n[2] Per-file profile")
    profile = file_profile(raw)
    profile.to_csv(OUTPUT_DIR / "file_profile.csv", index=False)
    print(profile.to_string(index=False))

    print("\n[3] Saved baseline model feature importances")
    importances = baseline_importances(features)
    importances.to_csv(OUTPUT_DIR / "baseline_importances.csv", index_label="feature")
    print(importances.head(10).to_string())
    print(
        "  Share held by cumulative counters: "
        f"{importances.loc[importances.index.isin(cumulative), 'importance'].sum():.3f}"
    )

    print("\n[4] Feature-group probe (RF, 100 trees, seed 42)")
    groups = {
        "all_37": features,
        "no_cumulative_counters": [c for c in features if c not in cumulative],
        "noise_floor_only": NOISE_FLOOR,
    }
    probe = feature_group_probe(X, y, sources, groups)
    probe.to_csv(OUTPUT_DIR / "feature_group_probe.csv", index=False)

    print("\n[5] Label noise in attack files (benign-level noise floor share)")
    noise = label_noise(raw)
    noise.to_csv(OUTPUT_DIR / "label_noise.csv", index=False)
    print(
        noise.drop_duplicates("attack_file")[
            ["attack_file", "file_benign_like_noise_share"]
        ].to_string(index=False)
    )

    print(f"\nAll diagnostics saved to: {OUTPUT_DIR}")
    print("No data, model or existing result files were modified.")


if __name__ == "__main__":
    main()
