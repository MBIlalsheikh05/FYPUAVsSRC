import plotly.graph_objects as go
import streamlit as st

from common import (
    SOURCE_COLUMN,
    diagnostics,
    kpi,
    page_header,
    pct,
    raw_data,
    scenario_family,
    scenario_label,
    section,
    show_chart,
)

FEATURE_GROUPS = {
    "Noise floor": [f"per_antenna_noise_floor_{i}" for i in range(1, 5)],
    "SINR": [f"sinr_per_antenna_{i}" for i in range(1, 5)],
    "Average RSSI": [f"per_antenna_avg_rssi_rx_data_frames_{i}" for i in range(1, 5)],
}


def render():
    page_header(
        "Data · JamShield",
        "Dataset explorer",
        "Twenty Wi-Fi recordings: 4 benign and 16 under constant, random or reactive jamming. "
        "Each row is one poll of one connected station.",
    )

    data = raw_data()
    profile = diagnostics("file_profile")

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        kpi("Recordings", "20", "4 benign · 16 jamming")
    with k2:
        kpi("Observations", f"{len(data):,}", "station polls")
    with k3:
        kpi("Benign share", pct((data["attack"] == 0).mean()), f"{int((data['attack'] == 0).sum()):,} rows")
    with k4:
        kpi("Raw features", "37", "v1 uses the 4 noise-floor features")

    section("Recordings")
    table = profile.assign(
        scenario=profile["file"].map(scenario_label),
        family=profile["file"].map(scenario_family),
    )[["family", "scenario", "rows", "stations", "median_noise_floor_1", "median_sinr_1",
       "median_avg_rssi_1", "benign_like_noise_share"]]
    table = table.sort_values(["family", "scenario"], key=lambda s: s.replace("Benign", " Benign"))
    st.dataframe(table, hide_index=True, height=36 * (len(table) + 1) + 4, column_config={
        "family": "Type", "scenario": "Scenario", "rows": "Rows", "stations": "Stations",
        "median_noise_floor_1": st.column_config.NumberColumn("Median noise floor (dBm)", format="%.0f"),
        "median_sinr_1": st.column_config.NumberColumn("Median SINR (dB)", format="%.0f"),
        "median_avg_rssi_1": st.column_config.NumberColumn("Median RSSI (dBm)", format="%.0f"),
        "benign_like_noise_share": st.column_config.ProgressColumn(
            "Rows at benign noise level", format="percent", min_value=0, max_value=1),
    })

    section("Explore a recording", "Per-antenna measurements over the recording.")
    files = sorted(data[SOURCE_COLUMN].unique(), key=lambda f: (scenario_family(f) != "Benign", f))
    c1, c2 = st.columns([2.5, 1])
    with c1:
        file = st.selectbox("Recording", files, format_func=lambda f: f"{scenario_family(f)} — {scenario_label(f)}",
                            key="explore_file")
    with c2:
        group = st.selectbox("Measurement", list(FEATURE_GROUPS), key="explore_group")

    rows = data[data[SOURCE_COLUMN] == file]
    fig = go.Figure()
    for i, column in enumerate(FEATURE_GROUPS[group], start=1):
        fig.add_scatter(x=rows["poll"], y=rows[column], mode="lines", name=f"Antenna {i}", line=dict(width=1.6),
                        hovertemplate=f"Antenna {i}<br>Poll %{{x}}<br>%{{y:.0f}}<extra></extra>")
    fig.update_layout(title=f"{group} per antenna — {scenario_label(file)}", xaxis_title="Poll",
                      yaxis_title="dB / dBm", hovermode="x unified")
    show_chart(fig, height=400)

    with st.expander("Raw rows (first 200)"):
        st.dataframe(rows.drop(columns=["noise_floor_mean", "sinr_mean"]).head(200), hide_index=True)
