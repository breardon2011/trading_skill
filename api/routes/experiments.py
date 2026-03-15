"""Experiments endpoints."""

import json
from fastapi import APIRouter, HTTPException, Query

from api.schemas import ExperimentSummary, ExperimentDetail
from config import EXPERIMENT_LOG, RESULTS_DIR

router = APIRouter()


def _parse_experiments() -> list[dict]:
    """Parse experiment_log.tsv into list of dicts."""
    if not EXPERIMENT_LOG.exists():
        return []

    lines = EXPERIMENT_LOG.read_text().strip().split("\n")
    if len(lines) <= 1:
        return []

    headers = lines[0].split("\t")
    experiments = []

    for line in lines[1:]:
        parts = line.split("\t")
        if len(parts) < len(headers):
            parts.extend([""] * (len(headers) - len(parts)))

        row = dict(zip(headers, parts))

        try:
            experiments.append({
                "exp_id": int(row.get("exp_id", 0)),
                "timestamp": row.get("timestamp", ""),
                "strategy_hash": row.get("strategy_hash", ""),
                "city": row.get("city", ""),
                "is_accuracy": float(row.get("is_accuracy", 0)),
                "is_sharpe": float(row.get("is_sharpe", 0)),
                "is_trades": int(float(row.get("is_trades", 0))),
                "oos_accuracy": float(row.get("oos_accuracy", 0)),
                "oos_sharpe": float(row.get("oos_sharpe", 0)),
                "oos_trades": int(float(row.get("oos_trades", 0))),
                "oos_edge": float(row.get("oos_edge", 0)),
                "oos_pnl": float(row.get("oos_pnl", 0)),
                "oos_brier": float(row.get("oos_brier", 0)),
                "passed": row.get("passed", "").lower() == "true",
                "committed": row.get("committed", "").lower() == "true",
                "pitfalls": row.get("pitfalls", ""),
                "notes": row.get("notes", ""),
            })
        except (ValueError, TypeError):
            continue

    return experiments


@router.get("/experiments", response_model=list[ExperimentSummary])
def list_experiments(
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    passed_only: bool = Query(False),
):
    """List experiment history."""
    experiments = _parse_experiments()

    if passed_only:
        experiments = [e for e in experiments if e["passed"]]

    # Most recent first
    experiments.reverse()
    return experiments[offset:offset + limit]


@router.get("/experiments/{exp_id}", response_model=ExperimentDetail)
def get_experiment(exp_id: int):
    """Get detailed experiment results."""
    experiments = _parse_experiments()
    match = [e for e in experiments if e["exp_id"] == exp_id]

    if not match:
        raise HTTPException(404, f"Experiment {exp_id} not found")

    exp = match[0]

    # Load backtest results if available
    results_file = RESULTS_DIR / f"exp_{exp_id:04d}" / "backtest_results.json"
    backtest_results = None
    if results_file.exists():
        try:
            backtest_results = json.loads(results_file.read_text())
        except json.JSONDecodeError:
            pass

    # Load strategy snapshot if available
    strategy_file = RESULTS_DIR / f"exp_{exp_id:04d}" / "strategy_snapshot.py"
    strategy_code = None
    if strategy_file.exists():
        strategy_code = strategy_file.read_text()

    return ExperimentDetail(
        **exp,
        strategy_code=strategy_code,
        backtest_results=backtest_results,
    )
