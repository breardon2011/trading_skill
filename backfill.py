"""
Backfill Script: Generates historical trade records from real KDEN weather data.
Simulates what the strategy *would have* predicted over the past 90 days,
then runs reflection cycles over sliding windows to demonstrate self-improvement.
"""

import random
import numpy as np
from datetime import datetime, timedelta, timezone

from data.ingest import fetch_historical_daily_highs, get_nws_forecast_high
from data.regime_tagger import tag_regime, REGIMES
from memory.episodic import get_connection, log_trade, get_trade_count
from memory.semantic import load_semantic, save_semantic
from memory.strategy_tree import StrategyTree
from eval.engine import run_eval
from reflection.loop import run_reflection


def generate_synthetic_forecast(actual_high: float, regime: str) -> float:
    """Generate a synthetic NWS forecast for historical data.
    Adds realistic bias + noise based on regime.
    """
    regime_bias = {
        "clear": 1.2,        # slight warm bias
        "cold_front": 3.5,   # overshoots high by 3-5°F
        "chinook": -4.0,     # undershoots (Chinook warming not captured)
        "heat_dome": -1.5,   # slight undershoot
    }
    bias = regime_bias.get(regime, 1.0)
    noise = np.random.normal(0, 2.0)
    return actual_high + bias + noise


def generate_synthetic_regime(day_of_year: int, actual_high: float) -> str:
    """Generate a plausible regime for a given day.
    Winter/spring: more cold fronts and chinooks.
    Summer: more heat domes.
    """
    if 60 <= day_of_year <= 150:  # Mar-May: spring transition
        weights = [0.30, 0.15, 0.05, 0.50]  # cold_front, chinook, heat_dome, clear
    elif 150 < day_of_year <= 270:  # Jun-Sep: summer
        weights = [0.05, 0.02, 0.25, 0.68]
    else:  # Oct-Feb: winter
        weights = [0.25, 0.20, 0.0, 0.55]

    return random.choices(REGIMES, weights=weights, k=1)[0]


def predict_probability(
    nws_forecast: float,
    actual_bracket_threshold: float,
    regime: str,
    semantic: dict,
    noise_scale: float = 0.10,
) -> float:
    """Simulate what the strategy would have predicted.

    The strategy predicts P(high > threshold) based on:
    - NWS forecast + bias correction
    - Regime confidence scaler
    - Some noise (representing model uncertainty)
    """
    station = "KDEN"
    corrections = semantic.get("bias_corrections", {}).get(station, {})
    scalers = semantic.get("regime_confidence_scalers", {})

    bias_key = f"{regime}_adj_f"
    bias = corrections.get(bias_key, 0)
    scaler = scalers.get(regime, 1.0)

    # Adjusted forecast
    adjusted = nws_forecast - bias * scaler

    # Convert to probability: how likely is high > threshold?
    diff = adjusted - actual_bracket_threshold
    # Sigmoid-like mapping: diff in °F -> probability
    base_prob = 1.0 / (1.0 + np.exp(-diff / 3.0))

    # Add noise
    noise = np.random.normal(0, noise_scale)
    prob = np.clip(base_prob + noise, 0.05, 0.95)

    return round(float(prob), 3)


def run_backfill(days: int = 90, run_reflections: bool = True):
    """Backfill historical trades and optionally run reflection cycles."""
    print(f"=== Backfilling {days} days of KDEN trades ===\n")

    conn = get_connection()
    semantic = load_semantic()
    tree = StrategyTree()

    # Try to fetch real historical data
    print("Fetching historical daily highs from IEM...")
    try:
        real_data = fetch_historical_daily_highs("DEN", days=days)
        print(f"  Got {len(real_data)} real daily records")
    except Exception as e:
        print(f"  Failed to fetch real data: {e}")
        print("  Generating fully synthetic data instead")
        real_data = []

    # Fill gaps with synthetic data
    all_days = []
    start_date = datetime.now(timezone.utc) - timedelta(days=days)

    for i in range(days):
        date = start_date + timedelta(days=i)
        date_str = date.strftime("%Y-%m-%d")

        # Check if we have real data for this date
        real_entry = next((d for d in real_data if d["date"] == date_str), None)

        if real_entry:
            actual_high = real_entry["actual_high_f"]
        else:
            # Seasonal synthetic high for Denver
            doy = date.timetuple().tm_yday
            seasonal_mean = 45 + 30 * np.sin((doy - 80) * 2 * np.pi / 365)
            actual_high = seasonal_mean + np.random.normal(0, 8)

        regime = generate_synthetic_regime(date.timetuple().tm_yday, actual_high)
        nws_forecast = generate_synthetic_forecast(actual_high, regime)

        # Market bracket: was actual high above the NWS-implied threshold?
        threshold = round(nws_forecast)  # Kalshi bracket centered on forecast
        outcome = 1 if actual_high >= threshold else 0

        predicted_prob = predict_probability(
            nws_forecast, threshold, regime, semantic
        )

        all_days.append({
            "date": date_str,
            "actual_high": actual_high,
            "nws_forecast": nws_forecast,
            "regime": regime,
            "threshold": threshold,
            "outcome": outcome,
            "predicted_prob": predicted_prob,
        })

    # Log trades in chronological order
    print(f"\nLogging {len(all_days)} trades...")
    trades_since_reflection = 0

    for day in all_days:
        trade_date = datetime.strptime(day["date"], "%Y-%m-%d").replace(
            hour=18, tzinfo=timezone.utc
        )
        log_trade(
            conn,
            market_id=f"KDEN-HIGH-{day['date']}",
            strategy_version=semantic["version"],
            predicted_prob=day["predicted_prob"],
            actual_outcome=day["outcome"],
            regime=day["regime"],
            station="KDEN",
            nws_forecast_f=day["nws_forecast"],
            app_forecast_f=day["nws_forecast"] + np.random.normal(0, 1),
            actual_high_f=day["actual_high"],
            spread_at_entry=round(random.uniform(0.02, 0.08), 3),
            trade_date=trade_date,
        )
        trades_since_reflection += 1

        # Run reflection every 15 trades
        if run_reflections and trades_since_reflection >= 15:
            print(f"\n--- Reflection at trade #{get_trade_count(conn)} ---")
            eval_report = run_eval(conn, window_days=30)

            if eval_report["n_trades"] >= 5:
                try:
                    result = run_reflection(conn, eval_report, semantic, tree)
                    trades_since_reflection = 0
                    # Reload semantic after reflection modified it
                    semantic = load_semantic()
                except Exception as e:
                    print(f"  Reflection failed: {e}")
                    trades_since_reflection = 0

    # Final eval
    print(f"\n=== Backfill Complete ===")
    print(f"Total trades: {get_trade_count(conn)}")
    final_eval = run_eval(conn, window_days=days)
    print(f"Overall Brier: {final_eval.get('overall_brier', 'N/A')}")
    print(f"By regime: {final_eval.get('by_regime', {})}")
    print(f"Strategy version: {semantic['version']}")

    return final_eval


if __name__ == "__main__":
    import sys
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    reflections = "--no-reflect" not in sys.argv
    run_backfill(days=days, run_reflections=reflections)
