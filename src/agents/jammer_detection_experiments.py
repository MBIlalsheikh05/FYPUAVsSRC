"""Agent 1 experiments: scenario-aware evaluation of feature sets and false-alarm remedies.

Uses the same protocol as ``evaluate_scenario_holdouts`` in
``src/agents/jammer_detection.py``: 4 benign x 16 attack held-out file pairs,
Random Forest with 100 trees, seed 42 and class_weight="balanced". Each
experiment changes one thing: the feature set, the model, or a training filter.

Outputs go to results/jammer_detection/experiments/:
  scenario_fold_results_<experiment>.csv   same columns as the baseline CSV,
                                           plus inference time and the
                                           threshold used by any filter or rule
  summary.csv                              fold mean/std, pooled metrics,
                                           per-benign-file FAR, inference time
  threshold_curve.csv                      pooled FAR / recall at several
                                           probability thresholds (RF only).
                                           Descriptive only: choosing a
                                           threshold from this table would use
                                           test data.

The original baseline CSV and model are never touched. No model is saved.

Run from the repository root with the project venv (scikit-learn 1.9.1):
  venv\\Scripts\\python.exe -m src.agents.jammer_detection_experiments
  venv\\Scripts\\python.exe -m src.agents.jammer_detection_experiments --experiments noise_only noise_rule
"""

import argparse
import time
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

from src.utils.feature_engineering import (
    NOISE_FLOOR,
    benign_like_noise_threshold,
    build_feature_matrix,
    load_raw_dataset,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = PROJECT_ROOT / "results" / "jammer_detection" / "experiments"

RANDOM_STATE = 42
METRICS = ["accuracy", "precision", "recall", "f1_score", "false_alarm_rate"]
PROBABILITY_THRESHOLDS = [0.5, 0.6, 0.7, 0.8, 0.9]

# name -> feature set, model ("rf" or "noise_rule"), training filter
EXPERIMENTS = {
    "baseline_37": {"features": "baseline_37", "model": "rf", "train_filter": False},
    "physical": {"features": "physical", "model": "rf", "train_filter": False},
    "physical_ratios": {"features": "physical_ratios", "model": "rf", "train_filter": False},
    "noise_only": {"features": "noise_only", "model": "rf", "train_filter": False},
    # False-alarm remedies:
    "noise_agg": {"features": "noise_agg", "model": "rf", "train_filter": False},
    "noise_smoothed": {"features": "noise_smoothed", "model": "rf", "train_filter": False},
    "noise_only_filtered": {"features": "noise_only", "model": "rf", "train_filter": True},
    "noise_smoothed_filtered": {"features": "noise_smoothed", "model": "rf", "train_filter": True},
    # Simple interpretable reference: attack if the mean noise floor is above
    # the 99th percentile of the benign training rows.
    "noise_rule": {"features": "noise_only", "model": "noise_rule", "train_filter": False},
}


def _confusion(y_true, predictions):
    return confusion_matrix(y_true, predictions, labels=[0, 1]).ravel()


def run_scenario_evaluation(name, spec, X, y, sources, noise_mean):
    """64-pair held-out evaluation (same protocol as the baseline).

    ``noise_mean`` (mean noise floor across antennas for each row) is used
    only by the training filter and the rule. Its threshold always comes from
    the training rows of the fold.
    """
    benign_files = sorted(sources[y.eq(0)].unique())
    attack_files = sorted(sources[y.eq(1)].unique())
    total = len(benign_files) * len(attack_files)

    results = []
    fold = 0
    start = time.time()

    for benign_file in benign_files:
        for attack_file in attack_files:
            fold += 1

            test_mask = sources.isin([benign_file, attack_file])
            train_mask = ~test_mask

            X_test, y_test = X.loc[test_mask], y.loc[test_mask]
            threshold = benign_like_noise_threshold(
                noise_mean[train_mask], y[train_mask]
            )

            if spec["train_filter"]:
                # Drop attack-labelled TRAINING rows whose noise floor is at
                # benign level (jammer probably inactive). Test labels are
                # never changed.
                keep = ~(y.eq(1) & noise_mean.le(threshold))
                train_mask = train_mask & keep

            X_train, y_train = X.loc[train_mask], y.loc[train_mask]

            probabilities = None
            t0 = time.perf_counter()

            if spec["model"] == "noise_rule":
                predictions = (noise_mean[test_mask] > threshold).astype(int).to_numpy()
            else:
                model = RandomForestClassifier(
                    n_estimators=100,
                    random_state=RANDOM_STATE,
                    class_weight="balanced",
                    n_jobs=-1,
                )
                model.fit(X_train, y_train)
                t0 = time.perf_counter()
                predictions = model.predict(X_test)
                probabilities = model.predict_proba(X_test)[:, 1]

            inference_seconds = time.perf_counter() - t0
            tn, fp, fn, tp = _confusion(y_test, predictions)

            row = {
                "fold": fold,
                "benign_test_file": benign_file,
                "attack_test_file": attack_file,
                "train_samples": len(X_train),
                "test_samples": len(X_test),
                "accuracy": accuracy_score(y_test, predictions),
                "precision": precision_score(y_test, predictions, zero_division=0),
                "recall": recall_score(y_test, predictions, zero_division=0),
                "f1_score": f1_score(y_test, predictions, zero_division=0),
                "false_alarm_rate": fp / (fp + tn) if (fp + tn) else 0.0,
                "tn": tn,
                "fp": fp,
                "fn": fn,
                "tp": tp,
                "inference_ms_per_sample": 1000 * inference_seconds / len(X_test),
                "noise_threshold_dbm": threshold,
            }

            if probabilities is not None:
                for t in PROBABILITY_THRESHOLDS:
                    _, fp_t, fn_t, tp_t = _confusion(
                        y_test, (probabilities >= t).astype(int)
                    )
                    row[f"fp@{t}"], row[f"fn@{t}"], row[f"tp@{t}"] = fp_t, fn_t, tp_t

            results.append(row)

            print(
                f"  [{name}] {fold:2d}/{total} {benign_file} + {attack_file}: "
                f"acc={row['accuracy']:.3f} FAR={row['false_alarm_rate']:.3f} "
                f"recall={row['recall']:.3f}",
                flush=True,
            )

    print(f"  [{name}] finished in {time.time() - start:.0f}s")
    return pd.DataFrame(results)


def summarise(folds, name, spec, n_features, n_rows):
    """Fold mean/std plus pooled (sample-level) metrics."""
    row = {
        "experiment": name,
        "feature_set": spec["features"],
        "model": spec["model"],
        "train_filter": spec["train_filter"],
        "n_features": n_features,
        "n_rows": n_rows,
        "folds": len(folds),
    }

    for metric in METRICS:
        row[f"mean_{metric}"] = folds[metric].mean()
        row[f"std_{metric}"] = folds[metric].std()

    # Pooled over all fold test sets. Files appear in several folds, so this
    # is a sample-weighted summary, not an independent estimate.
    tn, fp, fn, tp = (folds[c].sum() for c in ["tn", "fp", "fn", "tp"])
    row["pooled_accuracy"] = (tp + tn) / (tp + tn + fp + fn)
    row["pooled_precision"] = tp / (tp + fp) if (tp + fp) else 0.0
    row["pooled_recall"] = tp / (tp + fn) if (tp + fn) else 0.0
    row["pooled_f1_score"] = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0
    row["pooled_false_alarm_rate"] = fp / (fp + tn) if (fp + tn) else 0.0

    for benign_file, group in folds.groupby("benign_test_file"):
        row[f"FAR_{benign_file.removesuffix('.csv')}"] = group["false_alarm_rate"].mean()

    row["mean_inference_ms_per_sample"] = folds["inference_ms_per_sample"].mean()
    row["mean_noise_threshold_dbm"] = folds["noise_threshold_dbm"].mean()
    return row


def threshold_curve(folds, name):
    if f"fp@{PROBABILITY_THRESHOLDS[0]}" not in folds:
        return []

    benign_total = (folds["tn"] + folds["fp"]).sum()
    attack_total = (folds["tp"] + folds["fn"]).sum()

    return [
        {
            "experiment": name,
            "probability_threshold": t,
            "pooled_false_alarm_rate": folds[f"fp@{t}"].sum() / benign_total,
            "pooled_recall": folds[f"tp@{t}"].sum() / attack_total,
        }
        for t in PROBABILITY_THRESHOLDS
    ]


def _merge_save(new_rows, path, key):
    """Write new rows, keeping earlier rows for experiments not rerun now."""
    table = pd.DataFrame(new_rows)

    if path.exists() and not table.empty:
        previous = pd.read_csv(path)
        if key in previous:
            previous = previous[~previous[key].isin(table[key])]
            table = pd.concat([previous, table], ignore_index=True)

    if not table.empty:
        table.to_csv(path, index=False)

    return table


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--experiments",
        nargs="+",
        default=list(EXPERIMENTS),
        choices=list(EXPERIMENTS),
    )
    args = parser.parse_args()

    import sklearn

    print("\n========== AGENT 1 EXPERIMENTS ==========")
    print(f"scikit-learn {sklearn.__version__}\n")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    raw = load_raw_dataset()
    raw_noise_mean = raw[NOISE_FLOOR].mean(axis=1)

    summary_rows, curve_rows = [], []

    for name in args.experiments:
        spec = EXPERIMENTS[name]
        X, y, sources = build_feature_matrix(spec["features"], raw)
        noise_mean = raw_noise_mean.loc[X.index]
        print(f"\n--- {name}: {len(X)} rows, {X.shape[1]} features, model={spec['model']}, "
              f"train_filter={spec['train_filter']} ---")

        folds = run_scenario_evaluation(name, spec, X, y, sources, noise_mean)
        folds.to_csv(OUTPUT_DIR / f"scenario_fold_results_{name}.csv", index=False)

        summary_rows.append(summarise(folds, name, spec, X.shape[1], len(X)))
        curve_rows.extend(threshold_curve(folds, name))

    summary = _merge_save(summary_rows, OUTPUT_DIR / "summary.csv", "experiment")
    curve = _merge_save(curve_rows, OUTPUT_DIR / "threshold_curve.csv", "experiment")

    print("\n========== SUMMARY ==========")
    view = ["experiment", "n_features"] + [f"mean_{m}" for m in METRICS] + [
        "pooled_false_alarm_rate",
        "pooled_recall",
    ]
    print(summary[view].round(4).to_string(index=False))

    if not curve.empty:
        print("\n========== THRESHOLD CURVE (pooled, descriptive only) ==========")
        print(curve.round(4).to_string(index=False))

    print(f"\nSaved to: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
