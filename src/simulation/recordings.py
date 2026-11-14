"""Catalogue of JamShield recordings used as link-data sources in simulation.

Each recording is replayed row by row (one row = one poll of one station).
The data files are only read, never modified.
"""

from functools import lru_cache

from src.utils.feature_engineering import NOISE_FLOOR, SOURCE_COLUMN, load_raw_dataset

BENIGN = "benign"
FAMILIES = ("benign", "constant", "random", "reactive")

_CONDITIONS = {
    "10db": "10 dB", "20db": "20 dB", "25db": "25 dB",
    "dynamic_gain": "dynamic gain", "NLOS": "NLOS", "LOS": "LOS",
    "additional_end_devices": "extra end devices",
}

SINR = [f"sinr_per_antenna_{i}" for i in range(1, 5)]
AVG_RSSI = [f"per_antenna_avg_rssi_rx_data_frames_{i}" for i in range(1, 5)]


def scenario_family(filename):
    """'constant_jammer_gaussian_20db.csv' -> 'constant'; benign files -> 'benign'."""
    if filename.startswith("data_benign"):
        return BENIGN
    return filename.split("_")[0]


def scenario_label(filename):
    """'constant_jammer_gaussian_20db.csv' -> 'Constant · Gaussian · 20 dB'."""
    stem = filename.removesuffix(".csv")
    if stem.startswith("data_benign_"):
        return f"Benign {stem.rsplit('_', 1)[1]}"

    jammer, rest = stem.split("_jammer_")
    condition = next(c for c in _CONDITIONS if rest.endswith(c))
    waveform = rest[: -len(condition)].strip("_").replace("_", " ")
    return f"{jammer.capitalize()} · {waveform.capitalize()} · {_CONDITIONS[condition]}"


class RecordingStore:
    """In-memory access to every recording as a list of row dicts."""

    def __init__(self):
        data = load_raw_dataset()
        data["noise_floor_mean"] = data[NOISE_FLOOR].mean(axis=1)
        data["sinr_mean"] = data[SINR].mean(axis=1)
        data["rssi_mean"] = data[AVG_RSSI].mean(axis=1)

        self._rows = {
            name: group.drop(columns=[SOURCE_COLUMN]).to_dict("records")
            for name, group in data.groupby(SOURCE_COLUMN, sort=True)
        }

    def __contains__(self, recording):
        return recording in self._rows

    def rows(self, recording):
        return self._rows[recording]

    def catalogue(self):
        return [
            {
                "id": name,
                "label": scenario_label(name),
                "family": scenario_family(name),
                "rows": len(rows),
            }
            for name, rows in self._rows.items()
        ]


@lru_cache(maxsize=1)
def get_store():
    return RecordingStore()
