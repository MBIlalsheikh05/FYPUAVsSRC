"""Shared theme, data loading and UI helpers for the FYP dashboard.

The dashboard is display-only: it reads the saved dataset, saved results and
the saved Agent 1 model. It never trains models or writes files.
"""

import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.agents.jammer_detection_agent import MODEL_PATH, JammerDetectionAgent  # noqa: E402
from src.simulation.recordings import scenario_label  # noqa: E402,F401
from src.utils.feature_engineering import (  # noqa: E402
    NOISE_FLOOR,
    SOURCE_COLUMN,
    load_raw_dataset,
)

RESULTS_DIR = PROJECT_ROOT / "results" / "jammer_detection"
EXPERIMENTS_DIR = RESULTS_DIR / "experiments"
DIAGNOSTICS_DIR = RESULTS_DIR / "diagnostics"
BASELINE_RESULTS = RESULTS_DIR / "scenario_fold_results.csv"
SELECTED_EXPERIMENT = "noise_only_filtered"

# ---------------------------------------------------------------- colours ---
# Validated categorical palette (dataviz reference instance, light mode).
BLUE = "#2a78d6"      # slot 1 - benign / primary series
ORANGE = "#eb6834"    # slot 2 - jamming attack / secondary series
AQUA = "#1baf7a"      # slot 3 - always used with a legend or labels
MUTED = "#c9c7c1"     # de-emphasised marks
# Status colours - only for states, always shown with an icon and a label.
GOOD = "#0ca30c"
CRITICAL = "#d03b3b"
WARNING = "#fab219"
# Ink and surfaces.
INK = "#0b0b0b"
INK_2 = "#52514e"
INK_3 = "#7a7974"
SURFACE = "#fcfcfb"
GRID = "#ebe9e4"
# Sequential blue ramp for magnitude (heatmaps).
BLUE_RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"]

CLASS_COLORS = {"Benign": BLUE, "Jamming Attack": ORANGE}

EXPERIMENT_LABELS = {
    "baseline_37": "Baseline · all 37 features",
    "physical": "Physical signals (18)",
    "physical_ratios": "Physical + retry ratios (22)",
    "noise_only": "Noise floor only (4)",
    "noise_agg": "Noise aggregates (4)",
    "noise_smoothed": "Noise smoothed (8)",
    "noise_only_filtered": "Noise floor + filtered training (v1)",
    "noise_smoothed_filtered": "Noise smoothed + filtered training",
    "noise_rule": "Threshold rule (no ML)",
}

# ------------------------------------------------------------ plotly theme ---
_FONT = "Inter, Segoe UI, sans-serif"

pio.templates["fyp"] = go.layout.Template(
    layout=dict(
        font=dict(family=_FONT, size=15, color=INK_2),
        title=dict(font=dict(family=_FONT, size=18, color=INK), x=0, xanchor="left",
                   xref="container", yref="container", y=0.985, yanchor="top"),
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        colorway=[BLUE, ORANGE, AQUA, "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"],
        margin=dict(l=10, r=20, t=88, b=10),
        xaxis=dict(gridcolor=GRID, linecolor=GRID, zerolinecolor=GRID, ticks="",
                   title_font=dict(size=14, color=INK_2), tickfont=dict(size=13, color=INK_2),
                   automargin=True),
        yaxis=dict(gridcolor=GRID, linecolor=GRID, zerolinecolor=GRID, ticks="",
                   title_font=dict(size=14, color=INK_2), tickfont=dict(size=13, color=INK_2),
                   automargin=True),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="left", x=0,
                    font=dict(size=14, color=INK), title_text=""),
        hoverlabel=dict(bgcolor="white", bordercolor=GRID, font=dict(family=_FONT, size=14, color=INK)),
        hovermode="closest",
        bargap=0.35,
    )
)
pio.templates.default = "fyp"


def show_chart(fig, height=380, key=None):
    fig.update_layout(height=height)
    st.plotly_chart(
        fig,
        width="stretch",
        theme=None,
        key=key,
        config={"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]},
    )


# --------------------------------------------------------------------- CSS ---
CSS = f"""
<style>
.block-container {{ padding-top: 3.4rem; padding-bottom: 3rem; max-width: 1400px; }}
h1, h2, h3 {{ color: {INK}; letter-spacing: -0.01em; }}
h1 {{ font-weight: 700; }}
#MainMenu, footer {{ visibility: hidden; }}

.page-kicker {{ color: {BLUE}; font-weight: 600; font-size: 0.85rem;
               letter-spacing: 0.08em; text-transform: uppercase; margin-bottom: 0.2rem; }}
.page-title {{ font-size: 2.1rem; font-weight: 700; color: {INK}; line-height: 1.2; margin: 0; }}
.page-sub {{ font-size: 1.08rem; color: {INK_2}; margin: 0.45rem 0 1.4rem 0; max-width: 980px; line-height: 1.55; }}

.kpi {{ background: white; border: 1px solid {GRID}; border-radius: 12px; padding: 1.05rem 1.2rem; height: 100%; }}
.kpi-label {{ color: {INK_2}; font-size: 0.9rem; font-weight: 500; }}
.kpi-value {{ color: {INK}; font-size: 2.05rem; font-weight: 700; line-height: 1.15; margin-top: 0.25rem; }}
.kpi-note {{ color: {INK_3}; font-size: 0.85rem; margin-top: 0.3rem; }}
.kpi-before {{ color: {INK_3}; font-size: 0.95rem; text-decoration: line-through; margin-right: 0.4rem; }}

.section {{ font-size: 1.3rem; font-weight: 650; color: {INK}; margin: 1.6rem 0 0.2rem 0; }}
.section-sub {{ color: {INK_2}; font-size: 0.98rem; margin: 0 0 0.8rem 0; line-height: 1.5; }}

.banner {{ border-radius: 12px; padding: 1rem 1.3rem; display: flex; align-items: center; gap: 0.9rem;
           font-size: 1.25rem; font-weight: 650; border: 1px solid; }}
.banner small {{ display: block; font-size: 0.92rem; font-weight: 450; color: {INK_2}; margin-top: 0.15rem; }}
.banner-icon {{ font-size: 1.7rem; line-height: 1; }}
.banner-good {{ background: #eef8ee; border-color: #b9e2b9; color: #0a6d0a; }}
.banner-critical {{ background: #fdf0f0; border-color: #f0c2c2; color: #a52a2a; }}
.banner-idle {{ background: #f3f2ef; border-color: {GRID}; color: {INK_2}; }}

.badge {{ display: inline-block; padding: 0.15rem 0.6rem; border-radius: 999px; font-size: 0.8rem;
          font-weight: 600; border: 1px solid; }}
.badge-done {{ background: #eef8ee; color: #0a6d0a; border-color: #b9e2b9; }}
.badge-plan {{ background: #f3f2ef; color: {INK_2}; border-color: {GRID}; }}

.agent-card {{ background: white; border: 1px solid {GRID}; border-radius: 12px; padding: 1.1rem 1.2rem; height: 100%; }}
.agent-card h4 {{ margin: 0.5rem 0 0.35rem 0; font-size: 1.08rem; color: {INK}; }}
.agent-card p {{ margin: 0; color: {INK_2}; font-size: 0.93rem; line-height: 1.5; }}

.flow {{ display: flex; align-items: stretch; gap: 0.5rem; flex-wrap: wrap; margin: 0.4rem 0 0.6rem 0; }}
.flow-node {{ flex: 1 1 150px; background: white; border: 1px solid {GRID}; border-radius: 10px;
              padding: 0.8rem 0.9rem; text-align: center; font-weight: 600; color: {INK}; font-size: 0.95rem; }}
.flow-node span {{ display: block; font-weight: 450; color: {INK_3}; font-size: 0.8rem; margin-top: 0.25rem; }}
.flow-node.active {{ border: 2px solid {BLUE}; }}
.flow-node.planned {{ border-style: dashed; color: {INK_2}; }}
.flow-arrow {{ display: flex; align-items: center; color: {INK_3}; font-size: 1.3rem; }}

.note {{ background: #f6f5f2; border-left: 3px solid {BLUE}; padding: 0.75rem 1rem; border-radius: 6px;
         color: {INK_2}; font-size: 0.93rem; line-height: 1.5; }}
.agent-slot {{ background: white; border: 1px dashed {MUTED}; border-radius: 10px; padding: 0.85rem 1rem; }}
.agent-slot b {{ color: {INK}; }}
.agent-slot div {{ color: {INK_3}; font-size: 0.88rem; margin-top: 0.2rem; }}
</style>
"""


def apply_style():
    st.markdown(CSS, unsafe_allow_html=True)


def page_header(kicker, title, subtitle):
    st.markdown(
        f'<div class="page-kicker">{kicker}</div>'
        f'<div class="page-title">{title}</div>'
        f'<div class="page-sub">{subtitle}</div>',
        unsafe_allow_html=True,
    )


def section(title, subtitle=None):
    html = f'<div class="section">{title}</div>'
    if subtitle:
        html += f'<div class="section-sub">{subtitle}</div>'
    st.markdown(html, unsafe_allow_html=True)


def kpi(label, value, note="", before=None):
    before_html = f'<span class="kpi-before">{before}</span>' if before else ""
    st.markdown(
        f'<div class="kpi"><div class="kpi-label">{label}</div>'
        f'<div class="kpi-value">{before_html}{value}</div>'
        f'<div class="kpi-note">{note}</div></div>',
        unsafe_allow_html=True,
    )


def banner(kind, title, detail):
    icons = {"good": "✅", "critical": "⚠️", "idle": "⏸"}
    st.markdown(
        f'<div class="banner banner-{kind}"><div class="banner-icon">{icons[kind]}</div>'
        f"<div>{title}<small>{detail}</small></div></div>",
        unsafe_allow_html=True,
    )


def note(text):
    st.markdown(f'<div class="note">{text}</div>', unsafe_allow_html=True)


def pct(value, digits=1):
    return f"{100 * value:.{digits}f}%"


# ----------------------------------------------------------- file labels ---
# scenario_label is shared with the operations console (src/simulation/recordings.py).


def scenario_family(filename):
    if filename.startswith("data_benign"):
        return "Benign"
    return filename.split("_")[0].capitalize() + " jammer"


# ------------------------------------------------------------------ data ---
@st.cache_data(show_spinner="Loading JamShield dataset…")
def raw_data():
    data = load_raw_dataset()
    data["poll"] = data.groupby(SOURCE_COLUMN).cumcount() + 1
    data["noise_floor_mean"] = data[NOISE_FLOOR].mean(axis=1)
    data["sinr_mean"] = data[[f"sinr_per_antenna_{i}" for i in range(1, 5)]].mean(axis=1)
    return data


@st.cache_resource(show_spinner="Loading Agent 1 model…")
def agent():
    return JammerDetectionAgent.load(MODEL_PATH)


@st.cache_data(show_spinner="Running Agent 1 on all observations…")
def predictions():
    """Agent 1 report for every row (computed once, then replayed)."""
    data = raw_data()
    model = agent().model
    model.n_jobs = -1          # bulk scoring: use all cores
    try:
        reports = agent().assess_batch(data)
    finally:
        model.n_jobs = 1       # back to single-threaded for per-poll calls
    return pd.concat([data, reports], axis=1)


@st.cache_data
def single_inference_ms():
    """Measured latency of one assess() call after warm-up (median of 20)."""
    import time

    a = agent()
    obs = {c: -90.0 for c in NOISE_FLOOR}
    a.assess(obs)
    times = []
    for _ in range(20):
        t0 = time.perf_counter()
        a.assess(obs)
        times.append(1000 * (time.perf_counter() - t0))
    return float(pd.Series(times).median())


@st.cache_data
def experiment_summary():
    return pd.read_csv(EXPERIMENTS_DIR / "summary.csv")


@st.cache_data
def experiment_folds(name):
    return pd.read_csv(EXPERIMENTS_DIR / f"scenario_fold_results_{name}.csv")


@st.cache_data
def threshold_curve():
    return pd.read_csv(EXPERIMENTS_DIR / "threshold_curve.csv")


@st.cache_data
def diagnostics(name):
    return pd.read_csv(DIAGNOSTICS_DIR / f"{name}.csv")


def model_metadata():
    return agent().metadata


def decision_threshold():
    return agent().threshold
