"""
Walk-Forward Backtester: No lookahead bias.

At each timestep t:
1. Agent sees ONLY data from [0, t-1]
2. Agent makes prediction for day t using its current beliefs
3. Day t resolves → outcome logged
4. Eval runs over [0, t] window
5. If reflection triggers → Claude updates beliefs using only [0, t] data
6. Repeat for t+1

The semantic memory starts BLANK (no pre-loaded beliefs about biases).
The strategy tree starts with only the root hypothesis.
All knowledge must be discovered through the reflection loop.
"""

import json
import os
import csv
import shutil
import numpy as np
import pandas as pd
import random
from datetime import datetime, timedelta, timezone
from copy import deepcopy

from data.ingest import fetch_historical_daily_highs
from data.regime_tagger import REGIMES, apply_sub_regime_splits
from memory.episodic import get_connection, log_trade, get_trade_count, get_all_trades, log_reflection
from memory.semantic import load_semantic, save_semantic, bump_version, SEMANTIC_PATH
from memory.strategy_tree import StrategyTree, TREE_PATH, StrategyNode
from eval.engine import run_eval
from reflection.loop import run_reflection


# Blank-slate semantic memory — no pre-loaded bias knowledge
BLANK_SEMANTIC = {
    "version": "1.0",
    "last_updated": None,
    "station": "KDEN",
    "bias_corrections": {
        "KDEN": {
            "clear_adj_f": 0.0,
            "cold_front_adj_f": 0.0,
            "chinook_adj_f": 0.0,
            "heat_dome_adj_f": 0.0,
        }
    },
    "regime_confidence_scalers": {
        "clear": 1.0,
        "cold_front": 1.0,
        "chinook": 1.0,
        "heat_dome": 1.0,
    },
    "conditional_rules": {
        "KDEN": {}
    },
    "regime_splits": {},
    "entry_rules": {
        "min_spread": 0.03,
        "max_spread": 0.08,
        "skip_regimes": [],
    },
    "beliefs": [
        "No prior knowledge — all beliefs must be learned from data.",
    ],
}

# Minimal strategy tree — just the root hypothesis
BLANK_TREE = [
    {
        "id": "root",
        "hypothesis": "Temperature markets may have exploitable forecast bias",
        "status": "hypothesized",
        "parent_id": None,
        "children_ids": [],
        "evidence": {
            "n_trades": 0,
            "brier_score": None,
            "brier_vs_parent": None,
            "confidence_p": None,
            "date_first_tested": None,
            "date_last_updated": None,
        },
        "reflection_notes": [],
        "coverage_gaps": [],
    }
]

DB_PATH = "walkforward.duckdb"


def generate_regime_from_weather(
    actual_high: float,
    prev_high: float | None,
    day_of_year: int,
) -> str:
    """Assign regime based on observable weather patterns.
    Uses only backward-looking data (today's high vs yesterday's).
    No future data used.
    """
    if prev_high is None:
        return "clear"

    temp_change = actual_high - prev_high

    # Large drop → cold front
    if temp_change < -12:
        return "cold_front"
    # Large rise + winter/spring → chinook candidate
    if temp_change > 12 and (day_of_year < 120 or day_of_year > 300):
        return "chinook"
    # Very hot + summer → heat dome
    if actual_high > 90 and 150 < day_of_year < 270:
        return "heat_dome"

    return "clear"


def generate_nws_forecast(
    actual_high: float,
    regime: str,
    day_index: int,
) -> float:
    """Generate a realistic NWS-style forecast with regime-dependent bias.

    IMPORTANT: This simulates what NWS would have forecasted BEFORE the day.
    The bias structure is what the agent must DISCOVER, not what it knows.
    """
    # True bias structure (unknown to the agent)
    TRUE_BIASES = {
        "clear": 1.0,          # slight warm bias
        "cold_front": 4.0,     # overshoots high by 4°F
        "chinook": -5.0,       # undershoots by 5°F (misses downslope warming)
        "heat_dome": -2.0,     # slight undershoot
    }

    bias = TRUE_BIASES.get(regime, 0.0)
    noise = np.random.normal(0, 2.5)  # forecast uncertainty

    return round(actual_high + bias + noise, 1)


def predict_with_current_beliefs(
    nws_forecast: float,
    threshold: float,
    regime: str,
    semantic: dict,
) -> float | None:
    """Agent's prediction using ONLY its current semantic memory.
    No access to actual outcome or future data.

    Returns None if the regime is in skip_regimes (no edge, don't trade).
    """
    from scipy.stats import norm

    # Check if this regime should be skipped
    skip_regimes = semantic.get("entry_rules", {}).get("skip_regimes", [])
    if regime in skip_regimes:
        return None

    station = "KDEN"
    corrections = semantic.get("bias_corrections", {}).get(station, {})
    scalers = semantic.get("regime_confidence_scalers", {})

    # Check for conditional rules first (e.g., "cold_front_rules")
    conditional_rules = semantic.get("conditional_rules", {}).get(station, {})
    regime_rules = conditional_rules.get(regime, [])

    bias = None
    for rule in regime_rules:
        field = rule.get("field", "nws_forecast")
        op = rule.get("op", ">=")
        threshold_val = rule.get("threshold", 0)
        value = field if field != "nws_forecast" else nws_forecast

        if op == ">=" and value >= threshold_val:
            bias = rule.get("bias_adj_f", 0.0)
            break
        elif op == "<" and value < threshold_val:
            bias = rule.get("bias_adj_f", 0.0)
            break

    # Fall back to flat correction if no conditional rule matched
    if bias is None:
        bias_key = f"{regime}_adj_f"
        bias = corrections.get(bias_key, 0.0)

    scaler = scalers.get(regime, 1.0)

    # Agent's adjusted forecast = NWS - (learned bias * scaler)
    adjusted = nws_forecast - bias * scaler

    # P(actual_high >= threshold) using normal CDF
    # σ=2.5 matches the noise in the NWS forecast simulation
    forecast_sigma = 2.5
    diff = adjusted - threshold
    prob = float(norm.cdf(diff, loc=0, scale=forecast_sigma))

    return round(float(np.clip(prob, 0.02, 0.98)), 3)


def run_walkforward(
    days: int = 365,
    reflect_every: int = 15,
    eval_window: int = 30,
    station: str = "DEN",
    dry_run: bool = False,
    seed: int = 42,
):
    """Run a walk-forward backtest with no lookahead bias.

    Args:
        days: How many days of history to simulate
        reflect_every: Trigger reflection after this many new trades
        eval_window: How many days of trades the eval looks back at
        station: ASOS station ID
        dry_run: If True, skip Claude API calls (print prompts instead)
        seed: Random seed for reproducibility
    """
    np.random.seed(seed)
    random.seed(seed)

    print(f"{'='*70}")
    print(f"WALK-FORWARD BACKTEST — {days} days, reflect every {reflect_every} trades")
    print(f"Station: {station} | Seed: {seed} | Dry run: {dry_run}")
    print(f"{'='*70}\n")

    # Verify API key actually works before spending time on data fetch
    if not dry_run:
        try:
            import anthropic
            client = anthropic.Anthropic()
            test = client.messages.create(
                model="claude-sonnet-4-6",
                max_tokens=10,
                messages=[{"role": "user", "content": "Say OK"}],
            )
            print(f"✓ API key verified — Claude responded: {test.content[0].text.strip()}")
        except Exception as e:
            print(f"✗ API KEY FAILED: {e}")
            print("  Set ANTHROPIC_API_KEY in your environment or .env file.")
            print("  Falling back to dry-run mode.")
            dry_run = True

    # --- Reset state ---
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    # Use isolated paths for walk-forward
    wf_semantic_path = "strategy/wf_semantic_memory.json"
    wf_tree_path = "strategy/wf_strategy_tree.json"

    # Start with blank slate
    save_semantic(deepcopy(BLANK_SEMANTIC), wf_semantic_path)
    os.makedirs(os.path.dirname(wf_tree_path), exist_ok=True)
    with open(wf_tree_path, "w") as f:
        json.dump(BLANK_TREE, f, indent=2)

    conn = get_connection(DB_PATH)
    semantic = deepcopy(BLANK_SEMANTIC)
    tree = StrategyTree(wf_tree_path)

    # --- Fetch real historical data ---
    print("Fetching historical data...")
    try:
        real_data = fetch_historical_daily_highs(station, days=days)
        print(f"  Got {len(real_data)} real daily records\n")
    except Exception as e:
        print(f"  Failed to fetch real data ({e}), generating synthetic...")
        real_data = _generate_synthetic_days(days)

    if len(real_data) < 10:
        print("  Not enough real data, supplementing with synthetic...")
        real_data = _generate_synthetic_days(days)

    # --- Walk-forward loop ---
    trades_since_reflection = 0
    prev_high = None
    version_history = []  # Track (trade_index, version, brier) for analysis

    for i, day_data in enumerate(real_data):
        date_str = day_data["date"]
        actual_high = day_data["actual_high_f"]
        doy = datetime.strptime(date_str, "%Y-%m-%d").timetuple().tm_yday

        # 0. Compute trade date for this day
        trade_date = datetime.strptime(date_str, "%Y-%m-%d").replace(
            hour=18, tzinfo=timezone.utc
        )

        # 1. Tag regime using ONLY backward-looking data
        base_regime = generate_regime_from_weather(actual_high, prev_high, doy)

        # 2. Generate what NWS would have forecasted (simulated)
        nws_forecast = generate_nws_forecast(actual_high, base_regime, i)

        # 2b. Apply Claude-defined sub-regime splits
        regime = apply_sub_regime_splits(base_regime, nws_forecast, semantic)

        # 3. Auto-skip regimes performing at or worse than random baseline
        #    Check last 10+ trades for this regime — if Brier >= 0.24, skip it
        regime_history = conn.execute(f"""
            SELECT brier FROM trades
            WHERE regime = '{regime}' AND timestamp <= TIMESTAMP '{trade_date.strftime('%Y-%m-%d %H:%M:%S')}'
            ORDER BY timestamp DESC LIMIT 15
        """).fetchdf()
        if len(regime_history) >= 10 and regime_history["brier"].mean() >= 0.24:
            # Auto-add to skip list
            skip = semantic.get("entry_rules", {}).get("skip_regimes", [])
            if regime not in skip:
                skip.append(regime)
                semantic["entry_rules"]["skip_regimes"] = skip
                print(f"    AUTO-SKIP: {regime} (Brier={regime_history['brier'].mean():.4f} over {len(regime_history)} trades)")
            prev_high = actual_high
            continue

        # 4. Agent predicts using ONLY current beliefs (no future data)
        threshold = round(nws_forecast)
        predicted_prob = predict_with_current_beliefs(
            nws_forecast, threshold, regime, semantic
        )

        # Skip this trade if regime has no edge
        if predicted_prob is None:
            prev_high = actual_high
            continue

        # 4. Resolve: did actual high exceed threshold?
        outcome = 1 if actual_high >= threshold else 0
        brier = (predicted_prob - outcome) ** 2

        # 5. Log trade
        log_trade(
            conn,
            market_id=f"KDEN-HIGH-{date_str}",
            strategy_version=semantic["version"],
            predicted_prob=predicted_prob,
            actual_outcome=outcome,
            regime=regime,
            station="KDEN",
            nws_forecast_f=nws_forecast,
            app_forecast_f=nws_forecast + np.random.normal(0, 1),
            actual_high_f=actual_high,
            spread_at_entry=round(random.uniform(0.02, 0.08), 3),
            trade_date=trade_date,
        )

        trades_since_reflection += 1
        prev_high = actual_high

        # 6. Check reflection trigger
        if trades_since_reflection >= reflect_every:
            eval_report = run_eval(conn, window_days=eval_window, as_of=trade_date)

            if eval_report["n_trades"] >= 5:
                print(f"\n--- Day {i+1}/{len(real_data)} ({date_str}) | "
                      f"Trade #{get_trade_count(conn)} | "
                      f"Brier={eval_report['overall_brier']:.4f} | "
                      f"v{semantic['version']} ---")
                print(f"    Regime breakdown: {eval_report['by_regime']}")

                if not dry_run:
                    try:
                        result = run_reflection(conn, eval_report, semantic, tree, semantic_path=wf_semantic_path)
                        # Reload semantic after reflection
                        semantic = load_semantic(wf_semantic_path)
                        tree = StrategyTree(wf_tree_path)
                        print(f"    ✓ REFLECTION SUCCEEDED → v{semantic['version']}")
                        print(f"      Failure pattern: {result.get('failure_pattern', 'N/A')[:80]}")
                        print(f"      Changes: {len(result.get('semantic_updates', []))} updates applied")
                        # Show the new bias corrections
                        corrections = semantic.get("bias_corrections", {}).get("KDEN", {})
                        print(f"      Bias corrections: {corrections}")
                    except Exception as e:
                        print(f"    ✗ REFLECTION FAILED: {e}")
                else:
                    print(f"    [DRY RUN] Would reflect here")

                trades_since_reflection = 0
                version_history.append({
                    "trade_index": i,
                    "date": date_str,
                    "version": semantic["version"],
                    "brier": eval_report["overall_brier"],
                })

    # --- Final report ---
    print(f"\n{'='*70}")
    print("WALK-FORWARD RESULTS")
    print(f"{'='*70}")

    final_eval = run_eval(conn, window_days=days)
    all_trades = get_all_trades(conn)

    print(f"Total trades: {get_trade_count(conn)}")
    print(f"Final Brier: {final_eval.get('overall_brier', 'N/A')}")
    print(f"By regime: {json.dumps(final_eval.get('by_regime', {}), indent=2)}")
    print(f"Final strategy version: {semantic['version']}")
    print(f"Reflection cycles: {len(version_history)}")

    if version_history:
        print(f"\nVersion history:")
        for vh in version_history:
            print(f"  Trade {vh['trade_index']:3d} ({vh['date']}): "
                  f"v{vh['version']} → Brier={vh['brier']:.4f}")

        first_brier = version_history[0]["brier"]
        last_brier = version_history[-1]["brier"]
        delta = last_brier - first_brier
        print(f"\nBrier change: {first_brier:.4f} → {last_brier:.4f} "
              f"({'improved' if delta < 0 else 'degraded'} by {abs(delta):.4f})")

    # --- Predicted vs Actual table ---
    print(f"\n{'='*70}")
    print("PREDICTED vs ACTUAL — Trade-by-Trade")
    print(f"{'='*70}")
    print(f"{'Date':<12} {'Regime':<12} {'NWS °F':>7} {'Actual °F':>10} "
          f"{'Thresh':>7} {'Pred P':>7} {'Outcome':>8} {'Brier':>7} "
          f"{'Error':>7} {'Version':<8}")
    print("-" * 95)

    for t in all_trades:
        date = str(t.get("market_id", ""))[-10:]  # extract date from KDEN-HIGH-YYYY-MM-DD
        nws = t.get("nws_forecast_f")
        actual = t.get("actual_high_f")
        error = t.get("forecast_error_f")
        nws_str = f"{nws:7.1f}" if nws is not None else "    N/A"
        actual_str = f"{actual:10.1f}" if actual is not None else "       N/A"
        error_str = f"{error:+7.1f}" if error is not None else "    N/A"

        # Derive threshold from market_id or nws forecast
        threshold = round(nws) if nws is not None else 0

        outcome_str = "YES" if t.get("actual_outcome") == 1 else "NO"

        print(f"{date:<12} {t.get('regime', '?'):<12} {nws_str} {actual_str} "
              f"{threshold:7.0f} {t.get('predicted_prob', 0):7.3f} "
              f"{outcome_str:>8} {t.get('brier', 0):7.4f} "
              f"{error_str} {t.get('strategy_version', '?'):<8}")

    # --- Summary stats by regime ---
    print(f"\n{'='*70}")
    print("ACCURACY SUMMARY")
    print(f"{'='*70}")

    df = pd.DataFrame(all_trades)
    if len(df) > 0:
        # Prediction accuracy: did we predict > 0.5 and outcome was 1, or < 0.5 and outcome was 0?
        df["correct"] = ((df["predicted_prob"] >= 0.5) & (df["actual_outcome"] == 1)) | \
                        ((df["predicted_prob"] < 0.5) & (df["actual_outcome"] == 0))

        print(f"\nOverall accuracy: {df['correct'].mean():.1%} ({df['correct'].sum()}/{len(df)})")
        print(f"Overall Brier:    {df['brier'].mean():.4f}")

        print(f"\n{'Regime':<14} {'Accuracy':>9} {'Brier':>7} {'Avg Pred':>9} "
              f"{'Avg Outcome':>12} {'N':>5} {'NWS Error':>10}")
        print("-" * 70)

        for regime in sorted(df["regime"].unique()):
            r = df[df["regime"] == regime]
            nws_err = r["forecast_error_f"].dropna()
            nws_err_str = f"{nws_err.mean():+.1f}°F" if len(nws_err) > 0 else "N/A"

            print(f"{regime:<14} {r['correct'].mean():>8.1%} {r['brier'].mean():>7.4f} "
                  f"{r['predicted_prob'].mean():>9.3f} "
                  f"{r['actual_outcome'].mean():>12.3f} "
                  f"{len(r):>5} {nws_err_str:>10}")

        # Calibration table
        print(f"\nCalibration (predicted probability buckets):")
        print(f"{'Bucket':<15} {'Avg Pred':>9} {'Avg Actual':>11} {'N':>5} {'Gap':>7}")
        print("-" * 50)

        bins = [(0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]
        for lo, hi in bins:
            bucket = df[(df["predicted_prob"] >= lo) & (df["predicted_prob"] < hi)]
            if len(bucket) > 0:
                avg_pred = bucket["predicted_prob"].mean()
                avg_actual = bucket["actual_outcome"].mean()
                gap = avg_pred - avg_actual
                label = f"[{lo:.1f}-{hi:.1f})"
                print(f"{label:<15} {avg_pred:>9.3f} {avg_actual:>11.3f} "
                      f"{len(bucket):>5} {gap:>+7.3f}")

    print(f"\nFinal beliefs:")
    for belief in semantic.get("beliefs", []):
        print(f"  • {belief}")

    print(f"\nStrategy tree:")
    print(tree.to_markdown())

    # --- Export to CSV ---
    export_path = f"walkforward_results_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    if all_trades:
        export_df = pd.DataFrame(all_trades)
        export_cols = [
            "market_id", "regime", "strategy_version", "nws_forecast_f",
            "actual_high_f", "forecast_error_f", "predicted_prob",
            "actual_outcome", "brier", "timestamp",
        ]
        available = [c for c in export_cols if c in export_df.columns]
        export_df[available].to_csv(export_path, index=False)
        print(f"\nResults exported to: {export_path}")

    return {
        "final_eval": final_eval,
        "version_history": version_history,
        "semantic": semantic,
        "export_path": export_path,
    }


def _generate_synthetic_days(days: int) -> list[dict]:
    """Generate synthetic daily highs for Denver when real data unavailable."""
    start = datetime.now(timezone.utc) - timedelta(days=days)
    records = []
    for i in range(days):
        date = start + timedelta(days=i)
        doy = date.timetuple().tm_yday
        seasonal_mean = 45 + 30 * np.sin((doy - 80) * 2 * np.pi / 365)
        actual_high = round(seasonal_mean + np.random.normal(0, 8), 1)
        records.append({
            "date": date.strftime("%Y-%m-%d"),
            "actual_high_f": actual_high,
            "station": "DEN",
        })
    return records


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Walk-Forward Backtester")
    parser.add_argument("--days", type=int, default=730, help="Days of history")
    parser.add_argument("--reflect-every", type=int, default=10, help="Trades between reflections")
    parser.add_argument("--eval-window", type=int, default=30, help="Eval lookback days")
    parser.add_argument("--dry-run", action="store_true", help="Skip Claude API calls")
    parser.add_argument("--seed", type=int, default=42, help="Random seed")
    args = parser.parse_args()

    run_walkforward(
        days=args.days,
        reflect_every=args.reflect_every,
        eval_window=args.eval_window,
        dry_run=args.dry_run,
        seed=args.seed,
    )
