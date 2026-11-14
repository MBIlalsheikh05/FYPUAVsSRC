"""Feature sets for the Jammer Detection Agent (Agent 1).

Background (see the diagnosis plan / CLAUDE.md Section 13, Stage 2):
the 18 ``tx_*`` / ``rx_*`` columns in JamShield are cumulative counters.
They identify the recording session rather than the link condition, and the
scenario-aware evaluation shows that models trained on them do not
generalise to unseen source files.

This module builds alternative, physically motivated feature sets. It leaves
``dataset_loader.load_dataset()`` unchanged.

``station`` and ``_source_file`` are used here ONLY to group rows when
computing per-station differences. Neither is ever returned as a feature.
"""

import numpy as np
import pandas as pd

from src.utils.dataset_loader import DATA_DIR, TARGET_COLUMN, EXCLUDED_COLUMNS


SOURCE_COLUMN = "_source_file"
STATION_COLUMN = "station"

NOISE_FLOOR = [f"per_antenna_noise_floor_{i}" for i in range(1, 5)]
SINR = [f"sinr_per_antenna_{i}" for i in range(1, 5)]
AVG_RSSI = [f"per_antenna_avg_rssi_rx_data_frames_{i}" for i in range(1, 5)]
LAST_RSSI = [f"per_antenna_rssi_last_rx_data_frame_{i}" for i in range(1, 5)]
TX_RATE = ["rate_last_tx_pkt_min", "rate_last_tx_pkt_max"]

PHYSICAL = NOISE_FLOOR + SINR + AVG_RSSI + LAST_RSSI + TX_RATE

# Ratios of per-station differences between consecutive polls. There is no
# timestamp and the polling interval is unknown, so ratios are used: they do
# not depend on the length of the interval.
# name -> (numerator counter, denominator counter)
DELTA_RATIOS = {
    "retry_rate": ("tx_pkts_retries", "tx_total_pkts_sent"),
    "tx_failure_rate": ("tx_failures", "tx_total_pkts_sent"),
    "retry_exhausted_rate": ("tx_pkts_retry_exhausted", "tx_total_pkts_sent"),
    "rx_retry_rate": ("rx_total_pkts_retried", "rx_data_pkts"),
}


def load_raw_dataset():
    """Load all JamShield CSVs, keeping ``station`` and adding ``_source_file``.

    Uses the same files, label check and row order as ``load_dataset()``.
    """
    files = sorted(DATA_DIR.glob("*.csv"))

    if not files:
        raise FileNotFoundError(f"No CSV files found in {DATA_DIR}")

    frames = []

    for file in files:
        df = pd.read_csv(file)

        if TARGET_COLUMN not in df.columns:
            raise ValueError(f"Missing '{TARGET_COLUMN}' in {file.name}")

        df[SOURCE_COLUMN] = file.name
        frames.append(df)

    data = pd.concat(frames, ignore_index=True)

    if data[TARGET_COLUMN].isna().any():
        raise ValueError("Missing target labels found.")

    if set(data[TARGET_COLUMN].unique()) != {0, 1}:
        raise ValueError("Expected attack labels: 0 (benign), 1 (attack).")

    return data


def base_feature_columns(data):
    """The original 37 features, in the same order as ``load_dataset()``."""
    return [
        column
        for column in data.columns
        if column not in EXCLUDED_COLUMNS + [SOURCE_COLUMN]
    ]


def cumulative_counter_columns(data):
    """The cumulative ``tx_*`` / ``rx_*`` packet and byte counters."""
    return [
        column
        for column in base_feature_columns(data)
        if column.startswith(("tx_", "rx_"))
    ]


def _safe_ratio(numerator, denominator):
    """numerator / denominator. Gives 0 when the denominator is <= 0 (no traffic in the interval)."""
    numerator = numerator.clip(lower=0)
    result = np.where(denominator > 0, numerator / denominator.where(denominator > 0, 1), 0.0)
    return pd.Series(result, index=numerator.index)


def add_station_deltas(data):
    """Add interval-independent ratio features from per-station counter differences.

    Differences are computed within each (source file, station) group in the
    original row order. Rows cycle through stations, so each group is in time
    order. Because they are computed inside each file, no information crosses
    a file-level train/test split.

    The first row of each station has no previous poll, so it is dropped.
    Negative differences (counter resets, < 0.1% of rows) are treated as no
    traffic.
    """
    counters = sorted({c for pair in DELTA_RATIOS.values() for c in pair})

    deltas = data.groupby(
        [SOURCE_COLUMN, STATION_COLUMN], sort=False
    )[counters].diff()

    result = data.copy()

    for name, (numerator, denominator) in DELTA_RATIOS.items():
        result[name] = _safe_ratio(deltas[numerator], deltas[denominator])

    has_previous_poll = deltas[counters].notna().all(axis=1)

    return result.loc[has_previous_poll]


NOISE_AGGREGATES = [
    "noise_floor_mean",
    "noise_floor_max",
    "noise_floor_min",
    "noise_floor_spread",
]
SMOOTHING_WINDOW = 5
NOISE_SMOOTHED = [f"{c}_smoothed" for c in NOISE_FLOOR]
NOISE_AGGREGATES_SMOOTHED = [f"{c}_smoothed" for c in NOISE_AGGREGATES]


def add_noise_aggregates(data):
    """Summaries of the noise floor across the 4 antennas.

    A jammer raises the noise floor on every antenna by several dB. Small
    offsets on a single antenna (seen in data_benign_2, antennas 3 and 4) are
    session-specific, so cross-antenna summaries are less sensitive to them.
    """
    result = data.copy()
    noise = data[NOISE_FLOOR]
    result["noise_floor_mean"] = noise.mean(axis=1)
    result["noise_floor_max"] = noise.max(axis=1)
    result["noise_floor_min"] = noise.min(axis=1)
    result["noise_floor_spread"] = noise.max(axis=1) - noise.min(axis=1)
    return result


def add_noise_smoothing(data, window=SMOOTHING_WINDOW):
    """Causal rolling mean of the noise features over each station's last polls.

    Uses only the current poll and earlier ones (no look-ahead), so it could
    run online. Computed within each (source file, station) group, so nothing
    leaks across a file-level split. The first polls use as many earlier
    polls as exist (min_periods=1), so no rows are dropped.
    """
    result = add_noise_aggregates(data)
    columns = NOISE_FLOOR + NOISE_AGGREGATES

    smoothed = (
        result.groupby([SOURCE_COLUMN, STATION_COLUMN], sort=False)[columns]
        .rolling(window, min_periods=1)
        .mean()
        .reset_index(level=[0, 1], drop=True)
    )

    for column in columns:
        result[f"{column}_smoothed"] = smoothed[column]

    return result


FEATURE_SETS = {
    # Original 37 features (reproduces the existing baseline).
    "baseline_37": {"columns": None, "needs_deltas": False},
    # Signal-level measurements only. No cumulative counters.
    "physical": {"columns": PHYSICAL, "needs_deltas": False},
    # Signal-level measurements plus per-interval retry/failure ratios.
    "physical_ratios": {
        "columns": PHYSICAL + list(DELTA_RATIOS),
        "needs_deltas": True,
    },
    # Reference: noise floor only.
    "noise_only": {"columns": NOISE_FLOOR, "needs_deltas": False},
    # Noise floor summarised across antennas.
    "noise_agg": {"columns": NOISE_AGGREGATES, "transform": "aggregates"},
    # Per-antenna noise floor and aggregates, causally smoothed per station.
    "noise_smoothed": {
        "columns": NOISE_SMOOTHED + NOISE_AGGREGATES_SMOOTHED,
        "transform": "smoothing",
    },
}

_TRANSFORMS = {
    "aggregates": add_noise_aggregates,
    "smoothing": add_noise_smoothing,
}


def build_feature_matrix(feature_set, data=None):
    """Return (X, y, sources) for a named feature set.

    ``sources`` is metadata for the scenario-aware evaluation and must never
    be passed to the model.
    """
    if feature_set not in FEATURE_SETS:
        raise ValueError(
            f"Unknown feature set '{feature_set}'. "
            f"Choose from: {list(FEATURE_SETS)}"
        )

    if data is None:
        data = load_raw_dataset()

    spec = FEATURE_SETS[feature_set]

    if spec.get("needs_deltas"):
        data = add_station_deltas(data)

    if spec.get("transform"):
        data = _TRANSFORMS[spec["transform"]](data)

    columns = spec["columns"] or base_feature_columns(data)

    X = data[columns].apply(pd.to_numeric, errors="raise")
    y = data[TARGET_COLUMN].astype(int)
    sources = data[SOURCE_COLUMN]

    return X, y, sources


def benign_like_noise_threshold(X_train_noise_mean, y_train, quantile=0.99):
    """Mean noise floor (dBm) that covers `quantile` of the BENIGN training rows.

    Computed from training data only in each fold, so no test data is used.
    """
    return float(X_train_noise_mean[y_train.eq(0)].quantile(quantile))


if __name__ == "__main__":
    raw = load_raw_dataset()

    for name in FEATURE_SETS:
        X, y, sources = build_feature_matrix(name, raw)
        print(
            f"{name:16s} rows={len(X):6d} features={X.shape[1]:2d} "
            f"benign={int((y == 0).sum()):6d} attack={int((y == 1).sum()):6d} "
            f"NaN={int(X.isna().sum().sum())}"
        )
