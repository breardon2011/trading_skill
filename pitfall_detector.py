"""
Anti-Overfit & Research Quality Guard.
Detects common trading research pitfalls.
"""

from typing import Dict, List, Tuple
from backtester import ClimateBacktestMetrics
from config import EVAL_THRESHOLDS


def detect_pitfalls(
    is_metrics: ClimateBacktestMetrics,
    oos_metrics: ClimateBacktestMetrics,
    experiment_history: List[Dict] = None,
    strategy_code: str = "",
) -> Tuple[bool, List[Dict]]:
    """
    Run all pitfall checks on backtest results.

    Returns:
        (is_clean, pitfalls) where pitfalls is a list of
        {type, severity, message, recommendation}
    """
    pitfalls = []

    # 1. Overfit check: IS performance much better than OOS
    pitfalls.extend(_check_overfit(is_metrics, oos_metrics))

    # 2. Small sample
    pitfalls.extend(_check_small_sample(oos_metrics))

    # 3. Data snooping / multiple hypothesis testing
    if experiment_history:
        pitfalls.extend(_check_data_snooping(experiment_history))

    # 4. Look-ahead bias
    pitfalls.extend(_check_look_ahead(strategy_code))

    # 5. Seasonality bias
    if experiment_history:
        pitfalls.extend(_check_seasonality_bias(experiment_history))

    # 6. Transaction cost check
    pitfalls.extend(_check_transaction_costs(oos_metrics))

    # 7. Suspiciously good results
    pitfalls.extend(_check_too_good(oos_metrics))

    # 8. ML-specific overfit risks
    pitfalls.extend(_check_ml_overfit(strategy_code))

    is_clean = all(p["severity"] != "critical" for p in pitfalls)
    return is_clean, pitfalls


def _check_overfit(is_metrics: ClimateBacktestMetrics, oos_metrics: ClimateBacktestMetrics) -> List[Dict]:
    """IS Sharpe > 2x OOS Sharpe -> overfit warning."""
    pitfalls = []
    if is_metrics.sharpe_ratio > 0 and oos_metrics.sharpe_ratio > 0:
        ratio = is_metrics.sharpe_ratio / max(oos_metrics.sharpe_ratio, 0.001)
        if ratio > 3.0:
            pitfalls.append({
                "type": "overfit",
                "severity": "critical",
                "message": f"IS Sharpe ({is_metrics.sharpe_ratio:.2f}) is {ratio:.1f}x OOS Sharpe ({oos_metrics.sharpe_ratio:.2f})",
                "recommendation": "Simplify the strategy. Reduce parameters. Use regularization.",
            })
        elif ratio > 2.0:
            pitfalls.append({
                "type": "overfit",
                "severity": "warning",
                "message": f"IS Sharpe ({is_metrics.sharpe_ratio:.2f}) is {ratio:.1f}x OOS Sharpe ({oos_metrics.sharpe_ratio:.2f})",
                "recommendation": "Consider reducing model complexity.",
            })

    # Also check accuracy ratio
    if is_metrics.accuracy > 0 and oos_metrics.accuracy > 0:
        acc_ratio = is_metrics.accuracy / max(oos_metrics.accuracy, 0.01)
        if acc_ratio > 1.5:
            pitfalls.append({
                "type": "overfit",
                "severity": "warning",
                "message": f"IS accuracy ({is_metrics.accuracy:.1%}) much higher than OOS ({oos_metrics.accuracy:.1%})",
                "recommendation": "Strategy may be fitting to noise in training data.",
            })

    # Check IS/OOS ratio threshold
    if is_metrics.sharpe_ratio > 0 and oos_metrics.sharpe_ratio > 0:
        oos_ratio = oos_metrics.sharpe_ratio / is_metrics.sharpe_ratio
        if oos_ratio < EVAL_THRESHOLDS.get("min_is_oos_ratio", 0.5):
            pitfalls.append({
                "type": "overfit",
                "severity": "critical",
                "message": f"OOS/IS performance ratio ({oos_ratio:.2f}) below threshold ({EVAL_THRESHOLDS['min_is_oos_ratio']})",
                "recommendation": "OOS performance must be >= 50% of IS performance.",
            })

    return pitfalls


def _check_small_sample(oos_metrics: ClimateBacktestMetrics) -> List[Dict]:
    """Flag if too few resolved markets."""
    pitfalls = []
    if oos_metrics.total_trades < 30:
        severity = "critical" if oos_metrics.total_trades < 15 else "warning"
        pitfalls.append({
            "type": "small_sample",
            "severity": severity,
            "message": f"Only {oos_metrics.total_trades} OOS trades (need >= 30 for significance)",
            "recommendation": "Extend backtest period or add more cities.",
        })
    return pitfalls


def _check_data_snooping(experiment_history: List[Dict]) -> List[Dict]:
    """Count hypotheses tested on same dataset -> Bonferroni warning."""
    pitfalls = []
    n_experiments = len(experiment_history)
    if n_experiments > 20:
        # Bonferroni correction: significance level / number of tests
        effective_alpha = 0.05 / n_experiments
        pitfalls.append({
            "type": "data_snooping",
            "severity": "warning",
            "message": f"{n_experiments} hypotheses tested on same data. "
                       f"Bonferroni-adjusted significance: {effective_alpha:.4f}",
            "recommendation": "Reserve a holdout set that hasn't been used for any hypothesis testing.",
        })
    return pitfalls


def _check_look_ahead(strategy_code: str) -> List[Dict]:
    """Verify strategy doesn't use future data in predict(). train() may use actuals."""
    pitfalls = []
    suspicious_patterns = [
        ("actual_high", "Direct use of actual temperature in prediction"),
        ("actual_low", "Direct use of actual temperature in prediction"),
        ("actual_outcome", "Direct use of outcome in prediction"),
        ("settlement", "Reference to settlement value"),
    ]

    # If strategy has both train() and predict(), only check predict() section
    has_train = "def train" in strategy_code
    if has_train and "def predict" in strategy_code:
        predict_idx = strategy_code.index("def predict")
        check_code = strategy_code[predict_idx:]
    else:
        check_code = strategy_code

    for pattern, desc in suspicious_patterns:
        if pattern in check_code:
            lines = check_code.split("\n")
            for line in lines:
                stripped = line.strip()
                if pattern in stripped and not stripped.startswith("#") and not stripped.startswith('"""'):
                    pitfalls.append({
                        "type": "look_ahead",
                        "severity": "critical",
                        "message": f"Possible look-ahead bias: {desc}",
                        "recommendation": f"Remove reference to '{pattern}' from predict(). Use only forecast data.",
                    })
                    break
    return pitfalls


def _check_seasonality_bias(experiment_history: List[Dict]) -> List[Dict]:
    """Check if strategy only works in certain seasons."""
    pitfalls = []
    # This would need per-month breakdown of results
    # For now, flag if we haven't tested across seasons
    months_tested = set()
    for exp in experiment_history:
        if "date_range" in exp:
            # Parse months from date range
            pass
        if "month" in exp:
            months_tested.add(exp["month"])

    if months_tested and len(months_tested) < 4:
        pitfalls.append({
            "type": "seasonality_bias",
            "severity": "warning",
            "message": f"Only tested in {len(months_tested)} months. May not generalize across seasons.",
            "recommendation": "Test with data spanning all 4 seasons (12+ months).",
        })
    return pitfalls


def _check_transaction_costs(oos_metrics: ClimateBacktestMetrics) -> List[Dict]:
    """Verify edge exceeds Kalshi 7% fee."""
    pitfalls = []
    if oos_metrics.edge_pct < 7.0:
        pitfalls.append({
            "type": "insufficient_edge",
            "severity": "critical",
            "message": f"Average edge ({oos_metrics.edge_pct:.1f}%) below Kalshi fee (7%)",
            "recommendation": "Strategy edge must exceed transaction costs to be profitable.",
        })
    return pitfalls


def _check_too_good(oos_metrics: ClimateBacktestMetrics) -> List[Dict]:
    """Flag suspiciously good results."""
    pitfalls = []
    if oos_metrics.sharpe_ratio > 5.0:
        pitfalls.append({
            "type": "suspicious_results",
            "severity": "critical",
            "message": f"OOS Sharpe of {oos_metrics.sharpe_ratio:.2f} is suspiciously high",
            "recommendation": "Check for data leakage, look-ahead bias, or implementation bugs.",
        })
    if oos_metrics.accuracy > 0.90 and oos_metrics.total_trades > 20:
        pitfalls.append({
            "type": "suspicious_results",
            "severity": "warning",
            "message": f"OOS accuracy of {oos_metrics.accuracy:.1%} seems too high for weather prediction",
            "recommendation": "Verify no look-ahead bias. Weather is inherently uncertain.",
        })
    return pitfalls


def _check_ml_overfit(strategy_code: str) -> List[Dict]:
    """Flag ML models likely to overfit on small training data (~250 rows)."""
    import re
    pitfalls = []

    if "def train" not in strategy_code:
        return pitfalls  # Not an ML strategy

    depth_match = re.search(r'max_depth\s*=\s*(\d+)', strategy_code)
    if depth_match and int(depth_match.group(1)) > 5:
        pitfalls.append({
            "type": "ml_overfit_risk",
            "severity": "warning",
            "message": f"max_depth={depth_match.group(1)} is high for ~250 training samples",
            "recommendation": "Use max_depth<=3 for small datasets.",
        })

    est_match = re.search(r'n_estimators\s*=\s*(\d+)', strategy_code)
    if est_match and int(est_match.group(1)) > 100:
        pitfalls.append({
            "type": "ml_overfit_risk",
            "severity": "warning",
            "message": f"n_estimators={est_match.group(1)} is high for ~250 training samples",
            "recommendation": "Use n_estimators<=50 for small datasets.",
        })

    # Check for models known to overfit easily on small data
    risky_models = [
        ("RandomForest", "Random forests can memorize small datasets"),
        ("MLPClassifier", "Neural networks need more data than ~250 samples"),
        ("MLPRegressor", "Neural networks need more data than ~250 samples"),
    ]
    for model_name, reason in risky_models:
        if model_name in strategy_code and "max_depth" not in strategy_code:
            pitfalls.append({
                "type": "ml_overfit_risk",
                "severity": "warning",
                "message": f"{model_name} used without depth constraint: {reason}",
                "recommendation": f"Add regularization (max_depth, min_samples_leaf) to {model_name}.",
            })

    return pitfalls


def format_pitfall_report(pitfalls: List[Dict]) -> str:
    """Format pitfalls as a readable markdown report."""
    if not pitfalls:
        return "No pitfalls detected."

    lines = []
    critical = [p for p in pitfalls if p["severity"] == "critical"]
    warnings = [p for p in pitfalls if p["severity"] == "warning"]

    if critical:
        lines.append("### CRITICAL Issues")
        for p in critical:
            lines.append(f"- **{p['type']}**: {p['message']}")
            lines.append(f"  - Fix: {p['recommendation']}")

    if warnings:
        lines.append("### Warnings")
        for p in warnings:
            lines.append(f"- **{p['type']}**: {p['message']}")
            lines.append(f"  - Note: {p['recommendation']}")

    return "\n".join(lines)
