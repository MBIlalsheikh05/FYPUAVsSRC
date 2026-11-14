import plotly.graph_objects as go
import streamlit as st

from common import (
    BASELINE_RESULTS,
    BLUE,
    BLUE_RAMP,
    EXPERIMENT_LABELS,
    INK,
    MUTED,
    ORANGE,
    SELECTED_EXPERIMENT,
    experiment_folds,
    experiment_summary,
    kpi,
    note,
    page_header,
    pct,
    scenario_label,
    section,
    show_chart,
    threshold_curve,
)


def _metric_bars(summary, column, title, better):
    ordered = summary.sort_values(column, ascending=(better == "low"))
    colors = [BLUE if e == SELECTED_EXPERIMENT else MUTED for e in ordered["experiment"]]
    fig = go.Figure(go.Bar(
        x=ordered[column], y=[EXPERIMENT_LABELS[e] for e in ordered["experiment"]],
        orientation="h", marker=dict(color=colors, cornerradius=4),
        text=[pct(v) for v in ordered[column]], textposition="outside",
        textfont=dict(size=13, color=INK),
        hovertemplate="%{y}<br>" + title + ": %{x:.1%}<extra></extra>",
    ))
    fig.update_layout(title=title, xaxis=dict(range=[0, 1.12], tickformat=".0%"),
                      yaxis=dict(autorange="reversed"), showlegend=False)
    return fig


def _confusion(folds, title):
    tn, fp, fn, tp = (int(folds[c].sum()) for c in ["tn", "fp", "fn", "tp"])
    z = [[tn, fp], [fn, tp]]
    rows = [tn + fp, fn + tp]
    text = [[f"{v:,}<br>{v / rows[i]:.1%}" for v in row] for i, row in enumerate(z)]
    share = [[v / rows[i] for v in row] for i, row in enumerate(z)]
    fig = go.Figure(go.Heatmap(
        z=share, x=["Predicted benign", "Predicted attack"], y=["Actual benign", "Actual attack"],
        text=text, texttemplate="%{text}", textfont=dict(size=15),
        colorscale=[[0, BLUE_RAMP[0]], [1, BLUE_RAMP[5]]], zmin=0, zmax=1, showscale=False,
        xgap=2, ygap=2, hovertemplate="%{y} · %{x}<br>%{text}<extra></extra>",
    ))
    fig.update_layout(title=title, yaxis=dict(autorange="reversed"))
    return fig


def render():
    page_header(
        "Agent 1 · Evaluation results",
        "Scenario-aware evaluation of every configuration",
        "Each configuration is tested on 64 combinations of one held-out benign recording and one "
        "held-out jamming recording — the model never sees either during training. "
        "This measures how the detector performs in situations it has not encountered.",
    )

    summary = experiment_summary()
    s = summary.set_index("experiment")
    base, v1 = s.loc["baseline_37"], s.loc[SELECTED_EXPERIMENT]

    section("Before and after", "Original baseline vs the selected Agent 1 v1 configuration (fold mean).")
    cols = st.columns(5)
    for col, (label, key, fmt) in zip(cols, [
        ("False alarm rate", "mean_false_alarm_rate", pct),
        ("Accuracy", "mean_accuracy", pct),
        ("Precision", "mean_precision", pct),
        ("Recall", "mean_recall", pct),
        ("F1-score", "mean_f1_score", lambda v: f"{v:.2f}"),
    ]):
        with col:
            kpi(label, fmt(v1[key]), f"pooled: {fmt(v1[key.replace('mean_', 'pooled_')])}", before=fmt(base[key]))

    section("All experiments", "Highlighted: the configuration selected for Agent 1 v1. "
            "Lower false alarm rate is better; higher recall is better.")
    left, right = st.columns(2)
    with left:
        show_chart(_metric_bars(summary, "mean_false_alarm_rate", "False alarm rate", "low"), height=420)
    with right:
        show_chart(_metric_bars(summary, "mean_recall", "Recall (attack detection rate)", "high"), height=420)

    with st.expander("Full results table"):
        table = summary[["experiment", "n_features", "mean_accuracy", "mean_precision", "mean_recall",
                         "mean_f1_score", "mean_false_alarm_rate", "pooled_false_alarm_rate",
                         "pooled_recall"]].copy()
        table["experiment"] = table["experiment"].map(EXPERIMENT_LABELS)
        st.dataframe(table, hide_index=True, column_config={
            "experiment": "Configuration", "n_features": "Features",
            **{c: st.column_config.NumberColumn(c.replace("_", " ").replace("mean ", "").capitalize(),
                                                format="%.4f")
               for c in table.columns[2:]},
        })

    section("Per scenario", "How each held-out recording is handled: baseline vs v1.")
    choice = st.segmented_control("Compare v1 against", list(EXPERIMENT_LABELS),
                                  default="baseline_37", format_func=EXPERIMENT_LABELS.get,
                                  key="compare_to") or "baseline_37"
    other, mine = experiment_folds(choice), experiment_folds(SELECTED_EXPERIMENT)

    left, right = st.columns([1, 1.6])
    with left:
        far = (other.groupby("benign_test_file")["false_alarm_rate"].mean().to_frame("other")
               .join(mine.groupby("benign_test_file")["false_alarm_rate"].mean().to_frame("v1")))
        fig = go.Figure()
        for name, color, column in [(EXPERIMENT_LABELS[choice], MUTED, "other"),
                                    ("Agent 1 v1", BLUE, "v1")]:
            fig.add_bar(y=[scenario_label(f) for f in far.index], x=far[column], name=name,
                        orientation="h", marker=dict(color=color, cornerradius=4),
                        hovertemplate="%{y}<br>False alarm rate %{x:.1%}<extra>" + name + "</extra>")
        fig.update_layout(title="False alarm rate per benign recording", barmode="group",
                          xaxis=dict(tickformat=".0%", range=[0, 1.05]), yaxis=dict(autorange="reversed"))
        show_chart(fig, height=440)
    with right:
        rec = (other.groupby("attack_test_file")["recall"].mean().to_frame("other")
               .join(mine.groupby("attack_test_file")["recall"].mean().to_frame("v1"))
               .sort_values("v1"))
        fig = go.Figure()
        for name, color, column in [(EXPERIMENT_LABELS[choice], MUTED, "other"),
                                    ("Agent 1 v1", ORANGE, "v1")]:
            fig.add_bar(y=[scenario_label(f) for f in rec.index], x=rec[column], name=name,
                        orientation="h", marker=dict(color=color, cornerradius=4),
                        hovertemplate="%{y}<br>Recall %{x:.1%}<extra>" + name + "</extra>")
        fig.update_layout(title="Recall per jamming recording", barmode="group",
                          xaxis=dict(tickformat=".0%", range=[0, 1.05]))
        show_chart(fig, height=640)

    section("Confusion matrices", "Pooled over all 64 held-out test sets (rows sum to 100%).")
    left, right = st.columns(2)
    with left:
        show_chart(_confusion(experiment_folds("baseline_37"), "Baseline · all 37 features"), height=340)
    with right:
        show_chart(_confusion(mine, "Agent 1 v1 · noise floor + filtered training"), height=340)

    section("Decision threshold trade-off",
            "Raising the probability threshold reduces false alarms at the cost of recall. "
            "Descriptive only — v1 uses the default 0.5, not a threshold tuned on test data.")
    curve = threshold_curve()
    curve = curve[curve["experiment"] == SELECTED_EXPERIMENT]
    fig = go.Figure()
    fig.add_scatter(x=curve["probability_threshold"], y=curve["pooled_false_alarm_rate"], name="False alarm rate",
                    mode="lines+markers", line=dict(color=BLUE, width=2), marker=dict(size=9))
    fig.add_scatter(x=curve["probability_threshold"], y=curve["pooled_recall"], name="Recall",
                    mode="lines+markers", line=dict(color=ORANGE, width=2), marker=dict(size=9))
    fig.update_layout(title="Agent 1 v1 — pooled false alarm rate and recall by threshold",
                      xaxis_title="Probability threshold", yaxis=dict(tickformat=".0%", range=[0, 1]),
                      hovermode="x unified")
    show_chart(fig, height=360)

    note(f"Fold means are unweighted averages over 64 overlapping evaluations; pooled values sum "
         f"the confusion counts. Source files: <code>{BASELINE_RESULTS.name}</code> and "
         f"<code>results/jammer_detection/experiments/</code>.")
