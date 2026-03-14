"""
Climate-Adapted Walk-Forward Backtester.
Unlike price backtesting, we compare strategy predictions to actual NWS outcomes.
"""

import json
import importlib.util
import signal
import sys
import time
import numpy as np
from dataclasses import dataclass, asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from config import (
    EVAL_THRESHOLDS, KALSHI_FEE_PCT, STRATEGY_FILE, RESULTS_DIR,
    TRAIN_TIMEOUT_SEC,
)


@dataclass
class ClimateBacktestMetrics:
    """Metrics for a climate prediction backtest."""
    accuracy: float = 0.0          # % of correct bucket predictions
    brier_score: float = 1.0       # Calibration (lower = better)
    edge_pct: float = 0.0          # Avg edge over market price
    total_pnl: float = 0.0        # P&L after fees (in dollars, $1 per contract)
    sharpe_ratio: float = 0.0
    max_drawdown_pct: float = 0.0
    total_trades: int = 0
    win_rate: float = 0.0
    avg_confidence: float = 0.0
    return_pct: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


def load_strategy_module(strategy_path: str = None):
    """Dynamically load strategy.py and return the module."""
    if strategy_path is None:
        strategy_path = str(STRATEGY_FILE)
    mod_name = f"climate_strategy_{int(time.time() * 1000)}"
    spec = importlib.util.spec_from_file_location(mod_name, strategy_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        del sys.modules[mod_name]
        raise ImportError(f"Failed to load strategy from {strategy_path}: {e}")
    if not hasattr(mod, "predict"):
        raise AttributeError("strategy.py must export a 'predict' function")
    if hasattr(mod, "train"):
        print("  [backtester] Strategy defines train() - ML mode enabled")
    return mod


def train_strategy(
    strategy_module,
    historical_data: List[Dict],
    city: str,
    market_history: Dict,
) -> Tuple[bool, Optional[str]]:
    """
    Call strategy.train() if it exists. Prepares training data with actual outcomes.
    Returns (success: bool, error_msg: Optional[str]).
    """
    if not hasattr(strategy_module, "train"):
        return True, None  # Rule-based strategy, no training needed

    # Build enriched training records with actual outcomes
    training_records = []
    for day in historical_data:
        day_date = day["date"]
        actual_high = day.get("actual_high") or day.get("actual_temp") or 70
        actual_low = day.get("actual_low") or 50
        month = int(day_date[5:7]) if len(day_date) >= 7 else 6
        city_code = day.get("city", city)
        normals = _get_approx_normals(city_code, month)

        weather = {
            "forecast_high": actual_high + np.random.normal(0, 3),
            "forecast_low": actual_low + np.random.normal(0, 3),
            "precipitation": day.get("precipitation"),
            "max_wind": day.get("max_wind"),
            "month": month,
            "climate_normals": normals,
        }
        day_markets = (
            day.get("markets")
            or market_history.get(day_date, _synthetic_market_prices(day))
        )

        training_records.append({
            "date": day_date,
            "city": city_code,
            "weather_data": weather,
            "market_data": day_markets,
            "actual_outcome": {
                "actual_high": actual_high,
                "actual_low": actual_low,
            },
        })

    try:
        def _timeout_handler(signum, frame):
            raise TimeoutError(f"train() exceeded {TRAIN_TIMEOUT_SEC}s timeout")

        old_handler = signal.signal(signal.SIGALRM, _timeout_handler)
        signal.alarm(TRAIN_TIMEOUT_SEC)
        try:
            strategy_module.train(training_records, city)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old_handler)

        print(f"  [backtester] train() completed on {len(training_records)} records for {city}")
        return True, None
    except TimeoutError as e:
        return False, str(e)
    except Exception as e:
        return False, f"train() crashed: {type(e).__name__}: {e}"


def simulate_single_day(
    strategy_predict,
    city: str,
    day_date: str,
    weather_data: Dict,
    market_prices: Dict,
    actual_outcome: Dict,
) -> Dict:
    """
    Simulate one day of trading.

    Args:
        strategy_predict: The predict(city, date, weather_data, market_data) function
        city: City code
        day_date: Date string (YYYY-MM-DD)
        weather_data: Dict with forecast data available BEFORE market close
        market_prices: Dict of {bucket: price_cents} from Kalshi
        actual_outcome: Dict with actual high/low temperature

    Returns:
        Dict with trades, pnl, accuracy info
    """
    try:
        predictions = strategy_predict(city, day_date, weather_data, market_prices)
    except Exception as e:
        return {"error": str(e), "trades": [], "pnl": 0}

    if not predictions or not isinstance(predictions, dict):
        return {"trades": [], "pnl": 0, "skipped": True}

    actual_high = actual_outcome.get("actual_high")
    actual_low = actual_outcome.get("actual_low")

    trades = []
    day_pnl = 0.0

    for bucket, signal in predictions.items():
        confidence = signal.get("confidence", 0) if isinstance(signal, dict) else signal
        side = signal.get("side", "yes") if isinstance(signal, dict) else "yes"
        market_price = market_prices.get(bucket, {})
        price_cents = market_price.get("price", 50) if isinstance(market_price, dict) else market_price

        if confidence <= 0:
            continue

        # Determine if this bucket was correct
        bucket_correct = _check_bucket_outcome(bucket, actual_high, actual_low, market_price)

        # Calculate P&L per contract (Kalshi settles at 100 or 0)
        if side == "yes":
            cost = price_cents  # Buy yes at market price
            payout = 100 if bucket_correct else 0
        else:
            cost = 100 - price_cents  # Buy no
            payout = 100 if not bucket_correct else 0

        fee = cost * (KALSHI_FEE_PCT / 100.0)
        net_pnl = (payout - cost - fee) / 100.0  # Convert cents to dollars

        # Scale by confidence (number of contracts)
        num_contracts = max(1, int(confidence * 10))
        trade_pnl = net_pnl * num_contracts

        trades.append({
            "bucket": bucket,
            "side": side,
            "confidence": confidence,
            "price_cents": price_cents,
            "outcome": bucket_correct,
            "pnl": round(trade_pnl, 2),
            "contracts": num_contracts,
        })
        day_pnl += trade_pnl

    return {
        "date": day_date,
        "city": city,
        "trades": trades,
        "pnl": round(day_pnl, 2),
        "num_trades": len(trades),
    }


def _check_bucket_outcome(bucket: str, actual_high: Optional[float], actual_low: Optional[float],
                           market_info: Optional[Dict] = None) -> bool:
    """Check if the actual temperature settled YES for this bucket/contract."""
    # If market has explicit result from real data, use it
    if market_info and isinstance(market_info, dict):
        result = market_info.get("result", "")
        if result in ("yes", "no"):
            return result == "yes"

    # Fallback: parse bucket format
    import re
    actual = actual_high if actual_high is not None else actual_low
    if actual is None:
        return False

    # Kalshi strike format: "B87.5" means "above 87.5" (between bucket)
    # "T90" means "above 90" (top bucket)
    if isinstance(bucket, str):
        b_match = re.match(r'B(\d+\.?\d*)', bucket)
        if b_match:
            strike = float(b_match.group(1))
            return actual >= strike

        t_match = re.match(r'T(\d+\.?\d*)', bucket)
        if t_match:
            strike = float(t_match.group(1))
            return actual >= strike

    # Range format: "High 55-59F"
    range_match = re.search(r'(\d+)\s*[-–]\s*(\d+)', bucket)
    if range_match:
        low, high = float(range_match.group(1)), float(range_match.group(2))
        return low <= actual <= high

    return False


def run_backtest(
    strategy_module,
    historical_data: List[Dict],
    market_history: Dict,
) -> ClimateBacktestMetrics:
    """
    Run backtest over historical data.

    Args:
        strategy_module: Module with predict() function
        historical_data: List of {date, actual_high, actual_low, ...}
        market_history: Dict of {date: {bucket: price_cents}} synthetic or real market data

    Returns:
        ClimateBacktestMetrics
    """
    predict_fn = strategy_module.predict
    np.random.seed(42)  # Reproducible noise for forecast simulation
    daily_pnls = []
    all_trades = []
    correct_count = 0
    total_predictions = 0
    brier_scores = []
    edges = []

    for day in historical_data:
        day_date = day["date"]

        # Get actual temperature
        actual_temp = day.get("actual_temp")
        actual_high = day.get("actual_high") or actual_temp
        actual_low = day.get("actual_low") or actual_temp
        if actual_high is None:
            actual_high = 70
        if actual_low is None:
            actual_low = 50

        # Parse month for seasonal context
        month = int(day_date[5:7]) if len(day_date) >= 7 else 6

        # Approximate climate normals by city/month
        city_code = day.get("city", "AUS")
        normals = _get_approx_normals(city_code, month)

        weather = {
            "forecast_high": actual_high + np.random.normal(0, 3),
            "forecast_low": actual_low + np.random.normal(0, 3),
            "precipitation": day.get("precipitation"),
            "max_wind": day.get("max_wind"),
            "month": month,
            "day_of_week": None,
            "climate_normals": normals,
        }

        # Use real market data if available, otherwise synthetic
        day_markets = day.get("markets") or market_history.get(day_date, _synthetic_market_prices(day))

        result = simulate_single_day(
            predict_fn, day.get("city", "NYC"), day_date,
            weather, day_markets, day,
        )

        if result.get("error") or result.get("skipped"):
            continue

        daily_pnls.append(result["pnl"])
        all_trades.extend(result["trades"])

        for t in result["trades"]:
            total_predictions += 1
            if t["outcome"]:
                correct_count += 1
            # Brier score: (forecast_prob - outcome)^2
            prob = t["confidence"]
            outcome = 1.0 if t["outcome"] else 0.0
            brier_scores.append((prob - outcome) ** 2)
            # Edge: confidence vs market price
            market_prob = t["price_cents"] / 100.0
            edges.append(abs(prob - market_prob))

    if not daily_pnls:
        return ClimateBacktestMetrics()

    daily_pnls = np.array(daily_pnls)
    total_pnl = float(daily_pnls.sum())
    accuracy = correct_count / max(total_predictions, 1)
    brier = float(np.mean(brier_scores)) if brier_scores else 1.0
    avg_edge = float(np.mean(edges)) if edges else 0.0

    # Sharpe ratio (daily)
    if len(daily_pnls) > 1 and daily_pnls.std() > 0:
        sharpe = float((daily_pnls.mean() / daily_pnls.std()) * np.sqrt(252))
    else:
        sharpe = 0.0

    # Max drawdown
    cumulative = np.cumsum(daily_pnls)
    running_max = np.maximum.accumulate(cumulative)
    drawdowns = running_max - cumulative
    max_dd = float(drawdowns.max()) if len(drawdowns) > 0 else 0.0
    initial_capital = 1000.0
    max_dd_pct = (max_dd / initial_capital) * 100

    # Win rate
    winning_trades = sum(1 for t in all_trades if t["pnl"] > 0)
    win_rate = winning_trades / max(len(all_trades), 1)

    return_pct = (total_pnl / initial_capital) * 100

    return ClimateBacktestMetrics(
        accuracy=round(accuracy, 4),
        brier_score=round(brier, 4),
        edge_pct=round(avg_edge * 100, 2),
        total_pnl=round(total_pnl, 2),
        sharpe_ratio=round(sharpe, 4),
        max_drawdown_pct=round(max_dd_pct, 2),
        total_trades=len(all_trades),
        win_rate=round(win_rate, 4),
        avg_confidence=round(float(np.mean([t["confidence"] for t in all_trades])), 4) if all_trades else 0.0,
        return_pct=round(return_pct, 2),
    )


def _get_approx_normals(city: str, month: int) -> Dict:
    """Approximate climate normals for backtesting."""
    # Rough US city monthly high/low normals (Fahrenheit)
    _NORMALS = {
        "NYC": {1: (39, 26), 2: (42, 28), 3: (50, 35), 4: (62, 44), 5: (72, 54), 6: (80, 63),
                7: (85, 68), 8: (84, 67), 9: (76, 60), 10: (65, 49), 11: (54, 40), 12: (43, 30)},
        "CHI": {1: (31, 16), 2: (35, 20), 3: (47, 30), 4: (59, 40), 5: (70, 50), 6: (80, 60),
                7: (84, 66), 8: (82, 64), 9: (75, 56), 10: (62, 44), 11: (48, 33), 12: (34, 20)},
        "LAX": {1: (68, 49), 2: (68, 50), 3: (69, 52), 4: (72, 54), 5: (74, 58), 6: (78, 61),
                7: (84, 65), 8: (85, 65), 9: (83, 63), 10: (78, 58), 11: (73, 52), 12: (67, 48)},
        "MIA": {1: (76, 60), 2: (78, 62), 3: (80, 65), 4: (83, 68), 5: (87, 73), 6: (90, 76),
                7: (91, 77), 8: (91, 77), 9: (89, 76), 10: (86, 72), 11: (82, 67), 12: (78, 63)},
        "HOU": {1: (63, 42), 2: (67, 45), 3: (73, 52), 4: (80, 60), 5: (87, 68), 6: (92, 73),
                7: (94, 75), 8: (95, 75), 9: (90, 70), 10: (82, 60), 11: (72, 51), 12: (64, 43)},
        "PHX": {1: (67, 45), 2: (71, 48), 3: (77, 52), 4: (85, 59), 5: (95, 68), 6: (104, 78),
                7: (106, 84), 8: (104, 83), 9: (100, 77), 10: (89, 65), 11: (76, 52), 12: (66, 44)},
        "DEN": {1: (43, 16), 2: (45, 19), 3: (54, 27), 4: (61, 34), 5: (71, 44), 6: (82, 53),
                7: (88, 59), 8: (86, 57), 9: (78, 48), 10: (64, 36), 11: (51, 25), 12: (42, 16)},
        "ATL": {1: (52, 33), 2: (57, 37), 3: (64, 43), 4: (72, 50), 5: (80, 59), 6: (87, 67),
                7: (89, 71), 8: (88, 70), 9: (82, 64), 10: (73, 52), 11: (62, 42), 12: (54, 35)},
        "AUS": {1: (62, 40), 2: (66, 43), 3: (73, 50), 4: (80, 58), 5: (87, 66), 6: (93, 72),
                7: (97, 75), 8: (97, 75), 9: (91, 69), 10: (82, 59), 11: (71, 49), 12: (63, 41)},
        "PHIL": {1: (40, 26), 2: (44, 28), 3: (53, 35), 4: (64, 44), 5: (74, 54), 6: (83, 64),
                 7: (87, 69), 8: (85, 68), 9: (78, 60), 10: (67, 48), 11: (56, 39), 12: (44, 30)},
    }
    city_data = _NORMALS.get(city, _NORMALS["NYC"])
    high, low = city_data.get(month, (70, 50))
    return {"avg_high": high, "avg_low": low, "std_high": 7, "std_low": 6, "high": high, "low": low}


def _synthetic_market_prices(day: Dict) -> Dict:
    """
    Generate synthetic market prices when real Kalshi data isn't available.
    Creates temperature buckets around the actual temperature with realistic pricing.
    """
    actual_high = day.get("actual_high", 70)
    if actual_high is None:
        actual_high = 70

    buckets = {}
    # Create 5-degree buckets from actual-15 to actual+15
    center = int(round(actual_high / 5) * 5)
    for offset in range(-15, 20, 5):
        low = center + offset
        high = low + 4
        bucket = f"High {low}-{high}F"
        # Price = probability * 100 (in cents)
        # True bucket gets ~40-60c, adjacent ~15-25c, far ~5-10c
        dist = abs(offset) / 5
        if dist == 0:
            price = np.random.randint(35, 55)
        elif dist == 1:
            price = np.random.randint(15, 30)
        elif dist == 2:
            price = np.random.randint(5, 15)
        else:
            price = np.random.randint(2, 8)
        buckets[bucket] = {"price": price, "volume": np.random.randint(10, 200)}

    return buckets


def run_walk_forward(
    strategy_module,
    historical_data: List[Dict],
    market_history: Dict,
    train_pct: float = 0.7,
) -> Tuple[ClimateBacktestMetrics, ClimateBacktestMetrics]:
    """
    Walk-forward validation: train on first 70%, test on last 30%.
    If strategy defines train(), calls it on IS data before backtesting.
    Returns (in_sample_metrics, out_of_sample_metrics).
    """
    n = len(historical_data)
    split = int(n * train_pct)

    is_data = historical_data[:split]
    oos_data = historical_data[split:]

    # Train on IS data if strategy defines train() (ML mode)
    city = historical_data[0].get("city", "NYC") if historical_data else "NYC"
    np.random.seed(42)
    success, err = train_strategy(strategy_module, is_data, city, market_history)
    if not success:
        print(f"  [backtester] Training failed: {err}")
        return ClimateBacktestMetrics(), ClimateBacktestMetrics()

    is_metrics = run_backtest(strategy_module, is_data, market_history)
    oos_metrics = run_backtest(strategy_module, oos_data, market_history)

    return is_metrics, oos_metrics


def evaluate_oos(oos_metrics: ClimateBacktestMetrics) -> Tuple[bool, List[str]]:
    """Evaluate OOS metrics against thresholds."""
    reasons = []

    if oos_metrics.total_trades < EVAL_THRESHOLDS["min_oos_trades"]:
        reasons.append(f"too few trades: {oos_metrics.total_trades} (need >= {EVAL_THRESHOLDS['min_oos_trades']})")

    if oos_metrics.accuracy < EVAL_THRESHOLDS["min_oos_accuracy"]:
        reasons.append(f"low accuracy: {oos_metrics.accuracy:.1%} (need >= {EVAL_THRESHOLDS['min_oos_accuracy']:.0%})")

    if oos_metrics.edge_pct < EVAL_THRESHOLDS["min_oos_edge_pct"]:
        reasons.append(f"edge below fee: {oos_metrics.edge_pct:.1f}% (need >= {EVAL_THRESHOLDS['min_oos_edge_pct']:.0f}%)")

    if oos_metrics.max_drawdown_pct > EVAL_THRESHOLDS["max_oos_drawdown_pct"]:
        reasons.append(f"drawdown too high: {oos_metrics.max_drawdown_pct:.1f}%")

    if oos_metrics.sharpe_ratio <= EVAL_THRESHOLDS["min_oos_sharpe"]:
        reasons.append(f"low Sharpe: {oos_metrics.sharpe_ratio:.3f}")

    if oos_metrics.brier_score > EVAL_THRESHOLDS["max_brier_score"]:
        reasons.append(f"poor calibration: Brier={oos_metrics.brier_score:.3f}")

    return len(reasons) == 0, reasons


def save_backtest_results(exp_num: int, metrics: Dict):
    """Save backtest results to results directory."""
    exp_dir = RESULTS_DIR / f"exp_{exp_num:04d}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    (exp_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
