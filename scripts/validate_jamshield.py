from pathlib import Path
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

files = sorted(DATA_DIR.glob("*.csv"))

if not files:
    raise FileNotFoundError(f"No CSV files found in {DATA_DIR}")

frames = []
reference_columns = None

print(f"Found {len(files)} CSV files\n")

for file in files:
    df = pd.read_csv(file)

    print(f"{file.name}: {len(df):,} rows, {len(df.columns)} columns")

    if reference_columns is None:
        reference_columns = list(df.columns)
    elif list(df.columns) != reference_columns:
        print("  WARNING: Column names or order differ from first file")

    if "attack" not in df.columns:
        raise ValueError(f"Missing attack label in {file.name}")

    print(f"  Labels: {df['attack'].value_counts().to_dict()}")

    # Preserve source filename for scenario-aware evaluation.
    df["_source_file"] = file.name
    frames.append(df)

data = pd.concat(frames, ignore_index=True)

print("\n========== COMBINED DATASET ==========")
print("Total rows:", f"{len(data):,}")
print("Total columns including source:", len(data.columns))
print("\nClass distribution:")
print(data["attack"].value_counts(dropna=False).sort_index())

print("\nMissing cells:", int(data.isna().sum().sum()))

# Check exact duplicate rows across files using original columns only.
original_columns = reference_columns
duplicates = data.duplicated(subset=original_columns).sum()
print("Exact duplicates across all files:", int(duplicates))

# Check whether expected model features can be interpreted numerically.
excluded = {"sample", "station", "attack"}
candidate_features = [
    c for c in original_columns if c not in excluded
]

print("\n========== FEATURE CHECK ==========")
for column in candidate_features:
    numeric = pd.to_numeric(data[column], errors="coerce")
    invalid = int((numeric.isna() & data[column].notna()).sum())

    if invalid:
        print(f"{column}: {invalid} non-numeric values")


import numpy as np

print("\n========== LABEL VALIDATION ==========")
print("Missing attack labels:", int(data["attack"].isna().sum()))

label_values = set(data["attack"].dropna().unique())
expected_labels = {0, 1}
unexpected_labels = label_values - expected_labels

print("Expected labels: {0, 1}")
print("Unexpected labels:", unexpected_labels)

print("\n========== NUMERIC FEATURE VALIDATION ==========")

numeric_data = data[candidate_features].apply(
    pd.to_numeric, errors="coerce"
)

# Check infinite values.
infinite_counts = np.isinf(numeric_data).sum()
infinite_counts = infinite_counts[infinite_counts > 0]

if infinite_counts.empty:
    print("Infinite values: None found")
else:
    print("Features containing infinite values:")
    print(infinite_counts.to_dict())

# Check constant features.
constant_features = [
    column
    for column in candidate_features
    if data[column].nunique(dropna=False) <= 1
]

print("Constant features:", constant_features or "None found")

# Check whether numeric conversion introduced invalid values.
invalid_counts = {}

for column in candidate_features:
    converted = pd.to_numeric(data[column], errors="coerce")
    invalid = int((converted.isna() & data[column].notna()).sum())

    if invalid:
        invalid_counts[column] = invalid

print("Non-numeric values by feature:", invalid_counts or "None found")

print("\n========== SCHEMA VALIDATION ==========")
reference_set = set(reference_columns)

for file in files:
    columns = list(pd.read_csv(file, nrows=0).columns)
    missing_columns = sorted(reference_set - set(columns))
    extra_columns = sorted(set(columns) - reference_set)

    if missing_columns or extra_columns:
        print(f"{file.name}:")
        print("  Missing columns:", missing_columns)
        print("  Extra columns:", extra_columns)

print("\n========== FEATURE VARIABILITY ==========")
print("Candidate features:", len(candidate_features))
print("Constant features:", len(constant_features))
print("Variable features:", len(candidate_features) - len(constant_features))


print("\nLabel values:", sorted(data["attack"].dropna().unique()))
print("Source files by label:")
print(data.groupby("_source_file")["attack"].agg(["count", "nunique", "min", "max"]))

print("\nAudit complete. No original CSV files were modifiedddd.")
