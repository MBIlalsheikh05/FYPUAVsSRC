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

    # Validate target labels.
    if data[TARGET_COLUMN].isna().any():
        raise ValueError("Missing target labels found.")

    if set(data[TARGET_COLUMN].unique()) != {0, 1}:
        raise ValueError("Expected attack labels: 0 (benign), 1 (attack).")

    # Select numeric model features, excluding identifiers and target.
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
    print("Feature columns:", list(X.columns))
    print("\nClass distribution:")
    print(y.value_counts().sort_index())
    print("\nSource files:", sources.nunique())
