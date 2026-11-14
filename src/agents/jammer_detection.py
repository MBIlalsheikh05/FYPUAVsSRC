from pathlib import Path
import pandas as pd
import joblib
import numpy as np

from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
    classification_report,
)
from sklearn.model_selection import train_test_split

from src.utils.dataset_loader import load_dataset


# Project paths
PROJECT_ROOT = Path(__file__).resolve().parents[2]
MODEL_DIR = PROJECT_ROOT / "models"
MODEL_PATH = MODEL_DIR / "jammer_detection_rf.joblib"

RANDOM_STATE = 42


def calculate_false_alarm_rate(y_true, y_pred):
    """Calculate the proportion of benign samples incorrectly classified as attacks."""

    tn, fp, fn, tp = confusion_matrix(
        y_true, y_pred, labels=[0, 1]
    ).ravel()

    return fp / (fp + tn) if (fp + tn) > 0 else 0.0



def evaluate_scenario_holdouts(X, y, sources):

    print("\n========== SCENARIO-AWARE EVALUATION ==========\n")

    benign_files = sorted(
        sources[y.eq(0)].unique()
    )

    attack_files = sorted(
        sources[y.eq(1)].unique()
    )

    print(f"Benign scenarios: {len(benign_files)}")
    print(f"Attack scenarios: {len(attack_files)}")

    total_combinations = len(benign_files) * len(attack_files)

    print(f"Total evaluation combinations: {total_combinations}")

    results = []
    current_fold = 0

    for benign_file in benign_files:

        for attack_file in attack_files:

            current_fold += 1

            print(
                f"\n[{current_fold}/{total_combinations}] "
                f"Testing: {benign_file} + {attack_file}"
            )

            # Select complete source files for testing.
            test_mask = sources.isin([benign_file, attack_file])
            train_mask = ~test_mask

            X_train = X.loc[train_mask]
            X_test = X.loc[test_mask]

            y_train = y.loc[train_mask]
            y_test = y.loc[test_mask]

            # Train a fresh model for this combination.
            model = RandomForestClassifier(
                n_estimators=100,
                random_state=RANDOM_STATE,
                class_weight="balanced",
                n_jobs=-1
            )

            model.fit(X_train, y_train)

            predictions = model.predict(X_test)

            # Calculate evaluation metrics.
            tn, fp, fn, tp = confusion_matrix(
                y_test,
                predictions,
                labels=[0, 1]
            ).ravel()

            results.append({
                "fold": current_fold,
                "benign_test_file": benign_file,
                "attack_test_file": attack_file,
                "train_samples": len(X_train),
                "test_samples": len(X_test),
                "accuracy": accuracy_score(y_test, predictions),
                "precision": precision_score(
                    y_test, predictions, zero_division=0
                ),
                "recall": recall_score(
                    y_test, predictions, zero_division=0
                ),
                "f1_score": f1_score(
                    y_test, predictions, zero_division=0
                ),
                "false_alarm_rate": (
                    fp / (fp + tn) if (fp + tn) else 0.0
                ),
                "tn": tn,
                "fp": fp,
                "fn": fn,
                "tp": tp
            })

            print(
                f"Accuracy: {results[-1]['accuracy']:.4f} | "
                f"F1: {results[-1]['f1_score']:.4f}"
            )

    # Convert results into a DataFrame.
    results_df = pd.DataFrame(results)

    # Save individual fold results.
    results_dir = PROJECT_ROOT / "results" / "jammer_detection"
    results_dir.mkdir(parents=True, exist_ok=True)

    results_path = results_dir / "scenario_fold_results.csv"
    results_df.to_csv(results_path, index=False)

    # Calculate average performance across combinations.
    metric_columns = [
        "accuracy",
        "precision",
        "recall",
        "f1_score",
        "false_alarm_rate"
    ]

    print("\n========== SCENARIO EVALUATION SUMMARY ==========")

    print("\nMean performance:")
    print(results_df[metric_columns].mean().round(4))

    print("\nStandard deviation:")
    print(results_df[metric_columns].std().round(4))

    print(f"\nCompleted combinations: {len(results_df)}")
    print(f"Results saved to: {results_path}")

    return results_df


def main():

    print("\n========== JAMMER DETECTION AGENT ==========\n")

    # 1. Load dataset
    print("[1] Loading JamShield dataset...")

    X, y, sources = load_dataset()

    print(f"Samples: {len(X)}")
    print(f"Features: {len(X.columns)}")

    # 2. Split dataset
    print("\n[2] Splitting dataset (80/20)...")

    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=0.20,
        random_state=RANDOM_STATE,
        stratify=y
    )

    print(f"Training samples: {len(X_train)}")
    print(f"Testing samples: {len(X_test)}")

    # 3. Train Random Forest baseline
    print("\n[3] Training Random Forest classifier...")

    model = RandomForestClassifier(
        n_estimators=200,
        random_state=RANDOM_STATE,
        class_weight="balanced",
        n_jobs=-1
    )

    model.fit(X_train, y_train)

    print("Training completed.")

    # 4. Baseline predictions
    print("\n[4] Evaluating baseline model...")

    predictions = model.predict(X_test)

    # 5. Baseline metrics
    accuracy = accuracy_score(y_test, predictions)
    precision = precision_score(y_test, predictions, zero_division=0)
    recall = recall_score(y_test, predictions, zero_division=0)
    f1 = f1_score(y_test, predictions, zero_division=0)
    false_alarm = calculate_false_alarm_rate(y_test, predictions)

    print("\n========== BASELINE RESULTS ==========")

    print(f"Accuracy:          {accuracy:.4f}")
    print(f"Precision:         {precision:.4f}")
    print(f"Recall:            {recall:.4f}")
    print(f"F1 Score:          {f1:.4f}")
    print(f"False Alarm Rate:  {false_alarm:.4f}")

    print("\nClassification Report:")

    print(classification_report(
        y_test,
        predictions,
        target_names=["Benign", "Jamming Attack"],
        zero_division=0
    ))

    # 6. Scenario-aware evaluation
    print("\n[5] Starting scenario-aware evaluation...")

    evaluate_scenario_holdouts(X, y, sources)

    # 7. Save final baseline model
    print("\n[6] Saving trained baseline model...")

    MODEL_DIR.mkdir(parents=True, exist_ok=True)

    joblib.dump(
        {
            "model": model,
            "feature_columns": list(X.columns),
            "target_mapping": {
                0: "Benign",
                1: "Jamming Attack"
            }
        },
        MODEL_PATH
    )

    print(f"Model saved at: {MODEL_PATH}")

    print("\n========== AGENT 1 EVALUATION FINISHED ==========\n")
 
if __name__ == "__main__":
    main()
