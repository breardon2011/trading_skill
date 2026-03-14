"""
P5 — Demo Dashboard: Streamlit app showing Brier curve + strategy tree.
The two screens that win the hackathon.
"""

import streamlit as st
import plotly.graph_objects as go
import plotly.express as px
import pandas as pd
import numpy as np
import json
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from memory.episodic import get_connection, get_all_trades, get_reflection_log
from memory.semantic import load_semantic, to_markdown
from memory.strategy_tree import StrategyTree
from eval.engine import run_eval

st.set_page_config(
    page_title="Trading Skill — Self-Improving Agent",
    page_icon="🧠",
    layout="wide",
)

st.title("🧠 Self-Improving Trading Skill")
st.caption("Track 3: Agent skills that refine themselves through feedback loops, memory, and automated evals")


WF_DB_PATH = "walkforward.duckdb"


def get_db(path=WF_DB_PATH):
    """Read-only connection so dashboard doesn't lock the DB during walkforward runs."""
    import duckdb
    if not os.path.exists(path):
        st.error(f"No database found at {path}. Run `python3 walkforward.py` first.")
        st.stop()
    return duckdb.connect(path, read_only=True)


conn = get_db(WF_DB_PATH)

# ---- Sidebar ----
with st.sidebar:
    # Show when the DB was last modified so user knows which run they're viewing
    if os.path.exists(WF_DB_PATH):
        db_mtime = os.path.getmtime(WF_DB_PATH)
        from datetime import datetime as dt
        st.caption(f"DB last updated: {dt.fromtimestamp(db_mtime).strftime('%Y-%m-%d %H:%M:%S')}")
    else:
        st.warning("No walkforward.duckdb found. Run walkforward.py first.")

    st.header("Strategy State")
    semantic = load_semantic("strategy/wf_semantic_memory.json")
    st.metric("Strategy Version", f"v{semantic['version']}")
    st.metric("Station", semantic.get("station", "KDEN"))

    st.subheader("Bias Corrections (°F)")
    corrections = semantic.get("bias_corrections", {}).get("KDEN", {})
    for regime, adj in corrections.items():
        st.text(f"  {regime}: {adj:+.1f}")

    st.subheader("Confidence Scalers")
    scalers = semantic.get("regime_confidence_scalers", {})
    for regime, scaler in scalers.items():
        st.text(f"  {regime}: {scaler:.2f}")

    st.subheader("Current Beliefs")
    for belief in semantic.get("beliefs", []):
        st.text(f"  • {belief[:60]}...")

# ---- Tab Layout ----
tab0, tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
    "🏆 Before vs After",
    "📈 Learning Curve",
    "🎯 Predicted vs Actual",
    "🌳 Strategy Tree",
    "📊 Eval Report",
    "📝 Reflection Log",
    "🔍 Beliefs Changelog",
])

# ---- Tab 0: Before vs After (the demo summary) ----
with tab0:
    st.header("Before vs After: Self-Improvement Summary")

    all_trades_bva = get_all_trades(conn)
    reflections_bva = get_reflection_log(conn)

    if all_trades_bva:
        df_bva = pd.DataFrame(all_trades_bva)
        df_bva["timestamp"] = pd.to_datetime(df_bva["timestamp"])
        df_bva = df_bva.sort_values("timestamp")

        versions = sorted(
            df_bva["strategy_version"].unique(),
            key=lambda v: [int(x) for x in str(v).split(".")]
        )

        if len(versions) >= 2:
            first_version = versions[0]
            last_version = versions[-1]

            df_first = df_bva[df_bva["strategy_version"] == first_version]
            df_last = df_bva[df_bva["strategy_version"] == last_version]

            # --- Top-level before/after ---
            st.subheader("Overall Performance")
            col1, col2, col3 = st.columns([2, 1, 2])

            with col1:
                st.markdown(f"### Initial Strategy (v{first_version})")
                st.metric("Overall Brier", f"{df_first['brier'].mean():.4f}")
                st.metric("Accuracy", f"{((df_first['predicted_prob'] >= 0.5) == (df_first['actual_outcome'] == 1)).mean():.1%}")
                st.metric("Trades", len(df_first))
                st.markdown("**Bias Corrections:** All 0.0 (blank slate)")
                st.markdown("**Beliefs:** No prior knowledge")

            with col2:
                brier_delta = df_last["brier"].mean() - df_first["brier"].mean()
                st.markdown("###")
                st.markdown("###")
                if brier_delta < 0:
                    st.success(f"Brier improved by {abs(brier_delta):.4f}")
                else:
                    st.error(f"Brier degraded by {abs(brier_delta):.4f}")
                st.markdown(f"**{len(versions)} versions**")
                st.markdown(f"**{len(reflections_bva)} reflections**")

            with col3:
                st.markdown(f"### Final Strategy (v{last_version})")
                st.metric("Overall Brier", f"{df_last['brier'].mean():.4f}")
                st.metric("Accuracy", f"{((df_last['predicted_prob'] >= 0.5) == (df_last['actual_outcome'] == 1)).mean():.1%}")
                st.metric("Trades", len(df_last))

                corrections = semantic.get("bias_corrections", {}).get("KDEN", {})
                corrections_str = ", ".join(f"{k}: {v:+.1f}" for k, v in corrections.items() if v != 0.0)
                st.markdown(f"**Bias Corrections:** {corrections_str or 'None'}")

                skip = semantic.get("entry_rules", {}).get("skip_regimes", [])
                if skip:
                    st.markdown(f"**Skipping regimes:** {', '.join(skip)}")

                beliefs = semantic.get("beliefs", [])
                if beliefs:
                    st.markdown(f"**Beliefs:** {beliefs[0][:80]}...")

            # --- Per-regime before/after ---
            st.divider()
            st.subheader("Performance by Regime")

            regimes = sorted(df_bva["regime"].unique())
            cols = st.columns(len(regimes))

            for i, regime in enumerate(regimes):
                with cols[i]:
                    st.markdown(f"#### {regime}")
                    r_first = df_first[df_first["regime"] == regime]
                    r_last = df_last[df_last["regime"] == regime]

                    # Before
                    if len(r_first) > 0:
                        b_before = r_first["brier"].mean()
                        st.metric(
                            f"v{first_version} Brier",
                            f"{b_before:.4f}",
                            help=f"{len(r_first)} trades",
                        )
                    else:
                        b_before = None
                        st.metric(f"v{first_version} Brier", "N/A")

                    # After
                    if len(r_last) > 0:
                        b_after = r_last["brier"].mean()
                        delta = None
                        if b_before is not None:
                            delta = f"{b_after - b_before:+.4f}"
                        st.metric(
                            f"v{last_version} Brier",
                            f"{b_after:.4f}",
                            delta=delta,
                            delta_color="inverse",  # lower is better
                            help=f"{len(r_last)} trades",
                        )
                    else:
                        st.metric(f"v{last_version} Brier", "N/A")

                    # NWS error for context
                    r_all = df_bva[df_bva["regime"] == regime]
                    nws_err = r_all["forecast_error_f"].dropna()
                    if len(nws_err) > 0:
                        st.caption(f"Avg NWS error: {nws_err.mean():+.1f}°F ({len(r_all)} total trades)")

            # --- Brier by version chart ---
            st.divider()
            st.subheader("Brier Score Across All Versions")

            version_stats = df_bva.groupby("strategy_version").agg(
                brier=("brier", "mean"),
                n_trades=("brier", "count"),
            ).reset_index()
            # Sort versions numerically (1.0, 1.1, ..., 1.9, 1.10, 1.11)
            version_stats["_sort_key"] = version_stats["strategy_version"].apply(
                lambda v: [int(x) for x in str(v).split(".")]
            )
            version_stats = version_stats.sort_values("_sort_key").drop(columns=["_sort_key"])

            fig_versions = go.Figure()
            fig_versions.add_trace(go.Bar(
                x=version_stats["strategy_version"].apply(lambda v: f"v{v}"),
                y=version_stats["brier"],
                marker_color=["#F44336" if v == first_version else "#4CAF50" if v == last_version else "#2196F3"
                              for v in version_stats["strategy_version"]],
                text=version_stats.apply(lambda r: f"{r['brier']:.4f} (n={int(r['n_trades'])})", axis=1),
                textposition="outside",
            ))
            fig_versions.add_hline(y=0.25, line_dash="dot", line_color="red",
                                   annotation_text="Random baseline (0.25)")
            fig_versions.update_layout(
                xaxis_title="Strategy Version",
                yaxis_title="Mean Brier Score",
                yaxis_range=[0, 0.35],
                template="plotly_dark",
                height=400,
            )
            st.plotly_chart(fig_versions, use_container_width=True)

            # --- Reflection journey ---
            st.divider()
            st.subheader("The Learning Journey")
            if reflections_bva:
                for ref in reflections_bva:
                    v_before = ref.get("strategy_version_before", "?")
                    v_after = ref.get("strategy_version_after", "?")
                    pattern = ref.get("failure_pattern", "N/A")
                    frontier = ref.get("frontier_hypothesis", "")

                    with st.expander(f"v{v_before} → v{v_after} | Brier: {ref.get('overall_brier', 'N/A')}"):
                        st.markdown(f"**What failed:** {pattern}")
                        st.markdown(f"**Root cause:** {ref.get('root_cause', 'N/A')}")
                        if frontier:
                            st.markdown(f"**New hypothesis proposed:** {frontier}")
        else:
            st.info("Only one strategy version found. Run with reflections to see before/after comparison.")
    else:
        st.info("No trades yet. Run walkforward.py first.")

# ---- Tab 1: Learning Curve (THE demo centerpiece) ----
with tab1:
    st.header("Brier Score Over Time")
    st.caption("Lower is better. Vertical lines = reflection events. Watch the score drop after each one.")

    trades = get_all_trades(conn)
    reflections = get_reflection_log(conn)

    if trades:
        df = pd.DataFrame(trades)
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        df = df.sort_values("timestamp")

        # Rolling Brier score
        df["rolling_brier"] = df["brier"].rolling(window=15, min_periods=5).mean()

        fig = go.Figure()

        # Rolling Brier line
        fig.add_trace(go.Scatter(
            x=df["timestamp"],
            y=df["rolling_brier"],
            mode="lines",
            name="Rolling Brier (15-trade window)",
            line=dict(color="#2196F3", width=3),
        ))

        # Individual trade Brier scores (dots)
        fig.add_trace(go.Scatter(
            x=df["timestamp"],
            y=df["brier"],
            mode="markers",
            name="Individual trades",
            marker=dict(color="#90CAF9", size=4, opacity=0.5),
        ))

        # Reflection events as vertical lines
        # Find transition points: where strategy_version changes in the trade sequence
        if len(df) > 1:
            df["version_changed"] = df["strategy_version"] != df["strategy_version"].shift(1)
            transitions = df[df["version_changed"] & (df.index != df.index[0])]

            for _, trade in transitions.iterrows():
                ref_ts = trade["timestamp"]
                version = trade["strategy_version"]
                fig.add_shape(
                    type="line",
                    x0=ref_ts, x1=ref_ts,
                    y0=0, y1=0.35,
                    line=dict(color="#FFA726", width=2, dash="dash"),
                )
                fig.add_annotation(
                    x=ref_ts, y=0.34,
                    text=f"v{version}",
                    showarrow=False,
                    font=dict(color="#FFA726", size=10),
                    )

        # Reference line at 0.25 (random baseline)
        fig.add_hline(
            y=0.25, line_dash="dot", line_color="red",
            annotation_text="Random baseline (0.25)",
        )

        fig.update_layout(
            xaxis_title="Time",
            yaxis_title="Brier Score",
            yaxis_range=[0, 0.35],
            height=500,
            template="plotly_dark",
        )
        st.plotly_chart(fig, use_container_width=True)

        # Regime breakdown
        col1, col2, col3 = st.columns(3)
        with col1:
            regime_brier = df.groupby("regime")["brier"].mean().reset_index()
            fig_regime = px.bar(
                regime_brier, x="regime", y="brier",
                title="Mean Brier by Regime",
                color="regime",
                template="plotly_dark",
            )
            st.plotly_chart(fig_regime, use_container_width=True)

        with col2:
            version_brier = df.groupby("strategy_version")["brier"].mean().reset_index()
            fig_version = px.bar(
                version_brier, x="strategy_version", y="brier",
                title="Mean Brier by Strategy Version",
                color="strategy_version",
                template="plotly_dark",
            )
            st.plotly_chart(fig_version, use_container_width=True)

        with col3:
            st.metric("Total Trades", len(df))
            st.metric("Overall Brier", f"{df['brier'].mean():.4f}")
            st.metric("Best Regime", regime_brier.loc[regime_brier["brier"].idxmin(), "regime"])
            st.metric("Worst Regime", regime_brier.loc[regime_brier["brier"].idxmax(), "regime"])
    else:
        st.info("No trades yet. Run `python backfill.py` to populate historical data.")

# ---- Tab 2: Predicted vs Actual ----
with tab2:
    st.header("Predicted vs Actual Outcomes")
    st.caption("Every trade: what the agent predicted, what actually happened, and whether it was right.")

    pva_trades = get_all_trades(conn)
    if pva_trades:
        pva_df = pd.DataFrame(pva_trades)
        pva_df["timestamp"] = pd.to_datetime(pva_df["timestamp"])
        pva_df = pva_df.sort_values("timestamp")

        # Correct prediction: predicted > 0.5 and outcome=1, or predicted < 0.5 and outcome=0
        pva_df["correct"] = (
            ((pva_df["predicted_prob"] >= 0.5) & (pva_df["actual_outcome"] == 1)) |
            ((pva_df["predicted_prob"] < 0.5) & (pva_df["actual_outcome"] == 0))
        )
        pva_df["confidence"] = abs(pva_df["predicted_prob"] - 0.5) * 2  # 0=no confidence, 1=max

        # --- Top metrics ---
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Accuracy", f"{pva_df['correct'].mean():.1%}")
        col2.metric("Avg Brier", f"{pva_df['brier'].mean():.4f}")
        col3.metric("Avg Confidence", f"{pva_df['confidence'].mean():.1%}")
        if "forecast_error_f" in pva_df.columns:
            nws_err = pva_df["forecast_error_f"].dropna()
            col4.metric("Avg NWS Error", f"{nws_err.mean():+.1f}°F" if len(nws_err) > 0 else "N/A")

        # --- Scatter: Predicted probability vs Actual outcome ---
        fig_scatter = go.Figure()

        # Correct predictions (green)
        correct = pva_df[pva_df["correct"]]
        wrong = pva_df[~pva_df["correct"]]

        fig_scatter.add_trace(go.Scatter(
            x=correct["predicted_prob"],
            y=correct["actual_outcome"] + (np.random.rand(len(correct)) - 0.5) * 0.08,  # jitter
            mode="markers",
            name=f"Correct ({len(correct)})",
            marker=dict(color="#4CAF50", size=8, opacity=0.6),
            text=correct["regime"],
            hovertemplate="Pred: %{x:.2f}<br>Outcome: %{text}<br>Regime: %{text}",
        ))
        fig_scatter.add_trace(go.Scatter(
            x=wrong["predicted_prob"],
            y=wrong["actual_outcome"] + (np.random.rand(len(wrong)) - 0.5) * 0.08,
            mode="markers",
            name=f"Wrong ({len(wrong)})",
            marker=dict(color="#F44336", size=8, opacity=0.6, symbol="x"),
            text=wrong["regime"],
        ))

        # Decision boundary
        fig_scatter.add_vline(x=0.5, line_dash="dash", line_color="yellow", line_width=1)

        fig_scatter.update_layout(
            title="Predicted Probability vs Actual Outcome",
            xaxis_title="Predicted Probability (P(HIGH >= threshold))",
            yaxis_title="Actual Outcome (0=NO, 1=YES)",
            yaxis=dict(tickvals=[0, 1], ticktext=["NO", "YES"]),
            template="plotly_dark",
            height=400,
        )
        st.plotly_chart(fig_scatter, use_container_width=True)

        # --- NWS Forecast vs Actual Temperature ---
        if "nws_forecast_f" in pva_df.columns and "actual_high_f" in pva_df.columns:
            has_temps = pva_df.dropna(subset=["nws_forecast_f", "actual_high_f"])
            if len(has_temps) > 0:
                fig_temp = go.Figure()
                fig_temp.add_trace(go.Scatter(
                    x=has_temps["timestamp"],
                    y=has_temps["actual_high_f"],
                    mode="lines+markers",
                    name="Actual High °F",
                    line=dict(color="#FF7043", width=2),
                    marker=dict(size=5),
                ))
                fig_temp.add_trace(go.Scatter(
                    x=has_temps["timestamp"],
                    y=has_temps["nws_forecast_f"],
                    mode="lines+markers",
                    name="NWS Forecast °F",
                    line=dict(color="#42A5F5", width=2, dash="dot"),
                    marker=dict(size=5),
                ))

                # Color the gap between them
                fig_temp.update_layout(
                    title="NWS Forecast vs Actual High Temperature (KDEN)",
                    xaxis_title="Date",
                    yaxis_title="Temperature (°F)",
                    template="plotly_dark",
                    height=400,
                )
                st.plotly_chart(fig_temp, use_container_width=True)

                # Forecast error by regime
                if "forecast_error_f" in has_temps.columns:
                    err_by_regime = has_temps.groupby("regime")["forecast_error_f"].agg(
                        ["mean", "std", "count"]
                    ).reset_index()
                    err_by_regime.columns = ["Regime", "Mean Error (°F)", "Std Dev", "N"]
                    st.subheader("NWS Forecast Error by Regime")
                    st.caption("Positive = NWS overshot (predicted too high). Negative = NWS undershot.")
                    st.dataframe(err_by_regime.style.format({
                        "Mean Error (°F)": "{:+.1f}",
                        "Std Dev": "{:.1f}",
                    }), use_container_width=True)

        # --- Accuracy by regime ---
        st.subheader("Accuracy by Regime")
        regime_acc = pva_df.groupby("regime").agg(
            accuracy=("correct", "mean"),
            avg_brier=("brier", "mean"),
            avg_pred=("predicted_prob", "mean"),
            outcome_rate=("actual_outcome", "mean"),
            count=("correct", "count"),
        ).reset_index()

        fig_acc = px.bar(
            regime_acc, x="regime", y="accuracy",
            color="regime", title="Prediction Accuracy by Weather Regime",
            template="plotly_dark",
            text=regime_acc["accuracy"].apply(lambda x: f"{x:.0%}"),
        )
        fig_acc.update_layout(yaxis_range=[0, 1])
        st.plotly_chart(fig_acc, use_container_width=True)

        # --- Calibration scatter ---
        st.subheader("Calibration: Predicted vs Observed Frequency")
        bins = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.01]
        pva_df["prob_bin"] = pd.cut(pva_df["predicted_prob"], bins=bins, right=False)
        cal = pva_df.groupby("prob_bin", observed=True).agg(
            avg_pred=("predicted_prob", "mean"),
            avg_actual=("actual_outcome", "mean"),
            count=("actual_outcome", "count"),
        ).reset_index()

        if len(cal) > 0:
            fig_cal = go.Figure()
            fig_cal.add_trace(go.Scatter(
                x=cal["avg_pred"], y=cal["avg_actual"],
                mode="markers+lines", name="Agent calibration",
                marker=dict(size=cal["count"].clip(upper=30), color="#4CAF50"),
                line=dict(color="#4CAF50", width=2),
                text=cal["count"],
                hovertemplate="Pred: %{x:.2f}<br>Actual: %{y:.2f}<br>N: %{text}",
            ))
            fig_cal.add_trace(go.Scatter(
                x=[0, 1], y=[0, 1], mode="lines", name="Perfect",
                line=dict(color="gray", dash="dash"),
            ))
            fig_cal.update_layout(
                xaxis_title="Predicted Probability",
                yaxis_title="Observed Frequency",
                template="plotly_dark",
                height=400,
            )
            st.plotly_chart(fig_cal, use_container_width=True)

        # --- Full trade table ---
        st.subheader("Full Trade Log")
        display_cols = [
            "market_id", "regime", "strategy_version", "nws_forecast_f",
            "actual_high_f", "forecast_error_f", "predicted_prob",
            "actual_outcome", "brier", "correct",
        ]
        available = [c for c in display_cols if c in pva_df.columns]
        st.dataframe(
            pva_df[available].sort_values("market_id", ascending=False),
            use_container_width=True,
            height=400,
        )
    else:
        st.info("No trades yet. Run `python backfill.py` or `python walkforward.py` first.")

# ---- Tab 3: Strategy Tree ----
with tab3:
    st.header("Strategy Research Tree")

    st.caption("The agent's hypothesis graph. Frontier nodes (🔮) were proposed by Claude, not programmed.")

    tree = StrategyTree("strategy/wf_strategy_tree.json")
    nodes = tree.to_dict_list()

    if nodes:
        # Render as expandable tree
        st.markdown(tree.to_markdown())

        st.divider()

        # Interactive node explorer
        st.subheader("Node Explorer")
        node_ids = [n["id"] for n in nodes]
        selected = st.selectbox("Select a node", node_ids)

        if selected:
            node = tree.get_node(selected)
            if node:
                col1, col2 = st.columns(2)
                with col1:
                    st.markdown(f"**Hypothesis:** {node.hypothesis}")
                    st.markdown(f"**Status:** {node.status}")
                    st.markdown(f"**Parent:** {node.parent_id or 'root'}")
                    st.markdown(f"**Children:** {', '.join(node.children_ids) if node.children_ids else 'None'}")

                with col2:
                    st.markdown("**Evidence:**")
                    st.json(node.evidence)

                if node.reflection_notes:
                    st.markdown("**Reflection Notes:**")
                    for note in node.reflection_notes:
                        st.info(note)

                if node.coverage_gaps:
                    st.markdown("**Coverage Gaps:**")
                    for gap in node.coverage_gaps:
                        st.warning(gap)
    else:
        st.info("Strategy tree not initialized. Run backfill or main to populate.")

# ---- Tab 4: Current Eval Report ----
with tab4:
    st.header("Current Evaluation Report")

    window = st.slider("Evaluation window (days)", 3, 90, 7)
    report = run_eval(conn, window_days=window)

    if report["n_trades"] > 0:
        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Overall Brier", f"{report['overall_brier']:.4f}")
        col2.metric("N Trades", report["n_trades"])
        col3.metric("Degradation?", "⚠️ YES" if report["triggered"] else "✅ No")
        col4.metric("Worst Trade Brier", f"{report['worst_20'][0]['brier']:.4f}" if report["worst_20"] else "N/A")

        # Calibration curve
        if report["calibration"]:
            cal_df = pd.DataFrame(report["calibration"])
            fig_cal = go.Figure()
            fig_cal.add_trace(go.Scatter(
                x=cal_df["mean_predicted"], y=cal_df["mean_actual"],
                mode="lines+markers", name="Calibration",
                line=dict(color="#4CAF50", width=3),
            ))
            fig_cal.add_trace(go.Scatter(
                x=[0, 1], y=[0, 1],
                mode="lines", name="Perfect calibration",
                line=dict(color="gray", dash="dash"),
            ))
            fig_cal.update_layout(
                title="Calibration Curve (Reliability Diagram)",
                xaxis_title="Predicted Probability",
                yaxis_title="Actual Frequency",
                template="plotly_dark",
                height=400,
            )
            st.plotly_chart(fig_cal, use_container_width=True)

        # Worst 20 table
        st.subheader("Worst 20 Predictions")
        if report["worst_20"]:
            worst_df = pd.DataFrame(report["worst_20"])
            display_cols = ["market_id", "predicted_prob", "actual_outcome", "brier", "regime", "nws_forecast_f", "actual_high_f", "strategy_version"]
            available_cols = [c for c in display_cols if c in worst_df.columns]
            st.dataframe(worst_df[available_cols], use_container_width=True)
    else:
        st.info("No trades in evaluation window.")

# ---- Tab 5: Reflection Log ----
with tab5:
    st.header("Reflection Event Log")
    st.caption("Every reflection cycle: what failed, why, and what changed.")

    reflections = get_reflection_log(conn)
    if reflections:
        for ref in reversed(reflections):
            with st.expander(
                f"v{ref.get('strategy_version_before', '?')} → v{ref.get('strategy_version_after', '?')} | "
                f"Brier: {ref.get('overall_brier', 'N/A')}"
            ):
                st.markdown(f"**Timestamp:** {ref.get('timestamp', 'N/A')}")
                st.markdown(f"**Failure Pattern:** {ref.get('failure_pattern', 'N/A')}")
                st.markdown(f"**Root Cause:** {ref.get('root_cause', 'N/A')}")
                st.markdown(f"**Frontier Hypothesis:** {ref.get('frontier_hypothesis', 'N/A')}")

                changes = ref.get("changes_applied", "[]")
                if changes:
                    st.markdown("**Changes Applied:**")
                    try:
                        for change in json.loads(changes):
                            st.code(change)
                    except (json.JSONDecodeError, TypeError):
                        st.code(changes)
    else:
        st.info("No reflections yet. Run backfill with reflections to populate.")

# ---- Tab 6: Beliefs Changelog ----
with tab6:
    st.header("Beliefs Changelog")
    st.caption("How the agent's beliefs evolved over time.")

    try:
        changelog = conn.execute(
            "SELECT * FROM beliefs_changelog ORDER BY timestamp DESC"
        ).fetchdf()
        if len(changelog) > 0:
            for _, row in changelog.iterrows():
                with st.expander(f"v{row.get('strategy_version', '?')} — {row.get('summary', 'N/A')[:80]}"):
                    st.markdown(f"**Timestamp:** {row.get('timestamp', 'N/A')}")
                    st.markdown(f"**Summary:** {row.get('summary', 'N/A')}")
                    details = row.get("details", "{}")
                    try:
                        st.json(json.loads(details))
                    except (json.JSONDecodeError, TypeError):
                        st.text(details)
        else:
            st.info("No belief changes recorded yet.")
    except Exception:
        st.info("No belief changes recorded yet.")
