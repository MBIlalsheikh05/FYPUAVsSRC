import plotly.graph_objects as go
import streamlit as st

from common import (
    AQUA,
    BLUE,
    CLASS_COLORS,
    INK,
    INK_3,
    MUTED,
    ORANGE,
    SOURCE_COLUMN,
    diagnostics,
    model_metadata,
    note,
    page_header,
    pct,
    raw_data,
    scenario_label,
    section,
    show_chart,
)


def _step(number, title, text):
    section(f"{number}. {title}", text)


def render():
    page_header(
        "Agent 1 · Diagnosis",
        "Why the first model failed — and how it was fixed",
        "The original Random Forest scored 100% on a random train/test split but raised a false "
        "alarm on 96% of benign traffic from recordings it had not seen. These are the measured "
        "findings that explain the gap.",
    )

    data = raw_data()
    profile = diagnostics("file_profile")
    profile["class"] = profile["label"].map({0: "Benign", 1: "Jamming Attack"})

    # 1 - cumulative counters
    _step(1, "Packet counters only ever go up",
          "The 18 tx_/rx_ features are running totals since the device started. They describe "
          "how long a device has been running, not the current state of the link.")
    fig = go.Figure()
    for file, color in [("data_benign_1.csv", BLUE), ("data_benign_3.csv", ORANGE),
                        ("constant_jammer_gaussian_20db.csv", AQUA)]:
        rows = data[data[SOURCE_COLUMN] == file]
        station = rows["station"].iloc[0]
        rows = rows[rows["station"] == station].reset_index(drop=True)
        fig.add_scatter(x=rows.index + 1, y=rows["tx_total_pkts"], mode="lines", name=scenario_label(file),
                        line=dict(color=color, width=2),
                        hovertemplate="Poll %{x}<br>tx_total_pkts %{y:,}<extra>" + scenario_label(file) + "</extra>")
    fig.update_layout(title="tx_total_pkts for one station per recording",
                      xaxis_title="Poll (this station)", yaxis_title="Packets (cumulative)")
    show_chart(fig, height=360)

    # 2 - two setups
    _step(2, "Recordings cluster by session, not by benign vs jamming",
          "Each dot is one recording. Network-wide counters and signal strength place benign and "
          "jamming files side by side in session clusters — so the model learned <i>which session</i> "
          "a row came from instead of <i>whether jamming is present</i>. (Benign 2 and two reactive "
          "recordings sit between the two main clusters.)")
    fig = go.Figure()
    for cls, color in CLASS_COLORS.items():
        part = profile[profile["class"] == cls]
        fig.add_scatter(
            x=part["median_tx_mcast_bcast_bytes"] / 1e6, y=part["median_avg_rssi_1"], mode="markers",
            name=cls, marker=dict(size=13, color=color, line=dict(width=2, color="white")),
            text=[scenario_label(f) for f in part["file"]],
            hovertemplate="%{text}<br>Multicast bytes %{x:.0f} M<br>RSSI %{y:.0f} dBm<extra></extra>",
        )
    for x, y, text in [(272, -61.5, "Cluster A<br>Benign 1 + constant jammers"),
                       (470, -46.5, "Cluster B<br>Benign 3–4 + most random/reactive")]:
        fig.add_annotation(x=x, y=y, text=text, showarrow=False, font=dict(size=13, color=INK_3))
    fig.update_layout(title="Median network-wide multicast bytes vs median RSSI, per recording",
                      xaxis_title="tx_mcast_bcast_bytes (millions)", yaxis_title="Average RSSI, antenna 1 (dBm)")
    show_chart(fig, height=420)

    # 3 - importances
    _step(3, "The baseline relied heavily on those session counters",
          "Feature importance of the original model. Running-total counters carry about 39% of it.")
    imp = diagnostics("baseline_importances").head(14)
    imp["kind"] = imp["feature"].str.startswith(("tx_", "rx_")).map(
        {True: "Cumulative counter", False: "Signal measurement"})
    fig = go.Figure()
    for kind, color in [("Signal measurement", BLUE), ("Cumulative counter", ORANGE)]:
        part = imp[imp["kind"] == kind]
        fig.add_bar(x=part["importance"], y=part["feature"], orientation="h", name=kind,
                    marker=dict(color=color, cornerradius=4),
                    hovertemplate="%{y}<br>Importance %{x:.3f}<extra></extra>")
    fig.update_layout(title="Top 14 feature importances — original model",
                      yaxis=dict(categoryorder="total ascending"), xaxis_title="Importance")
    show_chart(fig, height=460)

    # 4 - probe
    _step(4, "Removing session-specific features fixes the false alarms",
          "Leave-one-file-out probe: false alarm rate on each unseen benign recording.")
    probe = diagnostics("feature_group_probe")
    far = probe[probe["metric"] == "false_alarm_rate"]
    groups = {"all_37": ("All 37 features", MUTED),
              "no_cumulative_counters": ("Counters removed (18)", ORANGE),
              "noise_floor_only": ("Noise floor only (4)", BLUE)}
    fig = go.Figure()
    for key, (name, color) in groups.items():
        part = far[far["feature_group"] == key]
        fig.add_bar(x=[scenario_label(f) for f in part["held_out_file"]], y=part["value"], name=name,
                    marker=dict(color=color, cornerradius=4),
                    hovertemplate="%{x}<br>False alarm rate %{y:.1%}<extra>" + name + "</extra>")
    fig.update_layout(title="False alarm rate on each held-out benign recording", barmode="group",
                      yaxis=dict(tickformat=".0%", range=[0, 1.05]))
    show_chart(fig, height=380)

    # 5 - noise floor
    _step(5, "Noise floor is the signal that generalises",
          "Jammers add RF energy, which raises the receiver noise floor. Benign recordings stay at "
          "about −90 dBm; constant jammers push it to −75…−82 dBm.")
    order = (data.groupby(SOURCE_COLUMN)["noise_floor_mean"].median().sort_values().index)
    fig = go.Figure()
    shown = set()
    for file in order:
        rows = data[data[SOURCE_COLUMN] == file]
        cls = "Benign" if rows["attack"].iloc[0] == 0 else "Jamming Attack"
        fig.add_box(x=rows["noise_floor_mean"], y=[scenario_label(file)] * len(rows), name=cls,
                    legendgroup=cls, showlegend=cls not in shown, orientation="h",
                    marker=dict(color=CLASS_COLORS[cls], size=3), line=dict(width=1.5),
                    boxpoints=False, hoverinfo="x")
        shown.add(cls)
    level = model_metadata()["training"]["filter_noise_threshold_dbm"]
    fig.add_vline(x=level, line=dict(color=INK_3, width=1.5, dash="dash"),
                  annotation_text=f"benign level {level:.1f} dBm", annotation_font=dict(size=13, color=INK_3))
    fig.update_layout(title="Mean noise floor distribution per recording (dBm)",
                      xaxis_title="dBm", yaxis=dict(autorange="reversed"))
    show_chart(fig, height=640)

    # 6 - label noise
    _step(6, "Some 'attack' rows were recorded while the jammer was off",
          "Labels are per file. Random and reactive jammers are intermittent, so many rows in their "
          "files have a perfectly normal noise floor. Agent 1 v1 leaves these rows out of training "
          "(test labels are never changed); they explain most of the remaining missed detections.")
    noise = (diagnostics("label_noise").drop_duplicates("attack_file")
             .sort_values("file_benign_like_noise_share"))
    fig = go.Figure(go.Bar(
        x=noise["file_benign_like_noise_share"], y=[scenario_label(f) for f in noise["attack_file"]],
        orientation="h", marker=dict(color=ORANGE, cornerradius=4),
        text=[pct(v, 0) for v in noise["file_benign_like_noise_share"]], textposition="outside",
        textfont=dict(size=13, color=INK),
        hovertemplate="%{y}<br>%{x:.1%} of rows at benign noise level<extra></extra>",
    ))
    fig.update_layout(title="Share of rows in each jamming recording with a benign-level noise floor",
                      xaxis=dict(tickformat=".0%", range=[0, 1]), showlegend=False)
    show_chart(fig, height=560)

    note("Of the attack rows Agent 1 v1 misses, 98.2% have a benign-level noise floor; on rows with "
         "a raised noise floor it detects 99.6%. This split uses the same noise threshold as the "
         "training filter, so it supports — but does not independently prove — the label-noise explanation.")
