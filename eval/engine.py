"""
P3 — Eval Engine: Brier scoring, regime-sliced reports, worst-20 extractor.
Also contains trigger logic for firing the reflection loop.
"""

import duckdb
import numpy as np
from typing import Optional
from memory.episodic import get_trades, get_trade_count


def compute_brier(predicted_prob: float, actual_outcome: int) -> float:
    """Brier score for a single prediction. Lower is better (0=perfect, 0.25=random)."""
    return (predicted_prob - actual_outcome) ** 2


def compute_calibration(trades: list[dict], n_bins: int = 10) -> list[dict]:
    """Compute calibration curve (reliability diagram data).
    Buckets predictions and measures actual frequency in each bucket.
    """
    if not trades:
        return []

    bins = np.linspace(0, 1, n_bins + 1)
    calibration = []

    for i in range(n_bins):
        lo, hi = bins[i], bins[i + 1]
        bucket = [t for t in trades if lo <= t["predicted_prob"] < hi]
        if bucket:
            mean_pred = np.mean([t["predicted_prob"] for t in bucket])
            mean_outcome = np.mean([t["actual_outcome"] for t in bucket])
            calibration.append({
                "bin_lo": round(lo, 2),
                "bin_hi": round(hi, 2),
                "mean_predicted": round(mean_pred, 4),
                "mean_actual": round(mean_outcome, 4),
                "count": len(bucket),
            })

    return calibration


def run_eval(conn: duckdb.DuckDBPyConnection, window_days: int = 7, as_of=None) -> dict:
    """Run a full evaluation over recent trades.

    Args:
        as_of: Reference timestamp for walk-forward backtesting.
               If None, uses MAX(timestamp) in the DB.

    Returns:
        EvalReport dict with overall Brier, regime-sliced Brier,
        worst-20 trades, calibration data, and degradation flag.
    """
    trades = get_trades(conn, window_days=window_days, as_of=as_of)

    if not trades:
        return {
            "overall_brier": None,
            "n_trades": 0,
            "by_regime": {},
            "by_version": {},
            "worst_20": [],
            "calibration": [],
            "triggered": False,
        }

    # Overall Brier
    briers = [t["brier"] for t in trades if t.get("brier") is not None]
    overall_brier = float(np.mean(briers)) if briers else None

    # By regime
    by_regime = {}
    regimes = set(t.get("regime", "unknown") for t in trades)
    for regime in regimes:
        regime_trades = [t for t in trades if t.get("regime") == regime]
        regime_briers = [t["brier"] for t in regime_trades if t.get("brier") is not None]
        if regime_briers:
            by_regime[regime] = {
                "brier": round(float(np.mean(regime_briers)), 4),
                "n_trades": len(regime_briers),
            }

    # By strategy version
    by_version = {}
    versions = set(t.get("strategy_version", "unknown") for t in trades)
    for version in versions:
        v_trades = [t for t in trades if t.get("strategy_version") == version]
        v_briers = [t["brier"] for t in v_trades if t.get("brier") is not None]
        if v_briers:
            by_version[version] = {
                "brier": round(float(np.mean(v_briers)), 4),
                "n_trades": len(v_briers),
            }

    # Worst 20
    sorted_trades = sorted(trades, key=lambda t: t.get("brier", 0), reverse=True)
    worst_20 = sorted_trades[:20]

    # Calibration
    calibration = compute_calibration(trades)

    # Degradation trigger: fire if Brier > 0.15
    triggered = overall_brier is not None and overall_brier > 0.15

    return {
        "overall_brier": round(overall_brier, 4) if overall_brier else None,
        "n_trades": len(trades),
        "by_regime": by_regime,
        "by_version": by_version,
        "worst_20": worst_20,
        "calibration": calibration,
        "triggered": triggered,
    }


def format_worst_trades(worst_trades: list[dict]) -> str:
    """Format worst trades as readable text for the reflection prompt."""
    if not worst_trades:
        return "No trades in evaluation window."

    lines = []
    for i, t in enumerate(worst_trades, 1):
        lines.append(
            f"{i}. market={t.get('market_id', '?')} "
            f"pred={t.get('predicted_prob', '?'):.2f} "
            f"outcome={t.get('actual_outcome', '?')} "
            f"brier={t.get('brier', '?'):.4f} "
            f"regime={t.get('regime', '?')} "
            f"nws_forecast={t.get('nws_forecast_f', '?')} "
            f"actual_high={t.get('actual_high_f', '?')} "
            f"error={t.get('forecast_error_f', '?')} "
            f"version={t.get('strategy_version', '?')}"
        )
    return "\n".join(lines)


def should_trigger_reflection(
    conn: duckdb.DuckDBPyConnection,
    eval_report: Optional[dict] = None,
    trades_since_last: int = 0,
) -> tuple[bool, str]:
    """Determine whether to trigger a reflection cycle.

    Returns:
        (should_trigger, reason)
    """
    if eval_report is None:
        eval_report = run_eval(conn)

    # Trigger 1: Degradation — Brier > 0.15
    if eval_report.get("triggered"):
        return True, f"degradation: Brier={eval_report['overall_brier']:.4f} > 0.15"

    # Trigger 2: Every 10 trades
    if trades_since_last >= 10:
        return True, f"periodic: {trades_since_last} trades since last reflection"

    # Trigger 3: Not enough data yet
    if eval_report["n_trades"] < 5:
        return False, f"insufficient data: only {eval_report['n_trades']} trades"

    return False, "no trigger condition met"
