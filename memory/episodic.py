"""
P2 — Episodic Memory: DuckDB-backed trade record store.
Every resolved prediction gets one row with full context.
"""

import duckdb
import uuid
from datetime import datetime, timezone
from typing import Optional

DB_PATH = "trades.duckdb"

SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id TEXT PRIMARY KEY,
    market_id TEXT,
    strategy_version TEXT,
    predicted_prob REAL,
    actual_outcome INTEGER,
    brier REAL,
    regime TEXT,
    station TEXT,
    nws_forecast_f REAL,
    app_forecast_f REAL,
    actual_high_f REAL,
    forecast_error_f REAL,
    spread_at_entry REAL,
    timestamp TIMESTAMP
);

CREATE TABLE IF NOT EXISTS reflection_log (
    id TEXT PRIMARY KEY,
    timestamp TIMESTAMP,
    strategy_version_before TEXT,
    strategy_version_after TEXT,
    overall_brier REAL,
    failure_pattern TEXT,
    root_cause TEXT,
    changes_applied TEXT,
    frontier_hypothesis TEXT
);

CREATE TABLE IF NOT EXISTS beliefs_changelog (
    id TEXT PRIMARY KEY,
    timestamp TIMESTAMP,
    strategy_version TEXT,
    summary TEXT,
    details TEXT
);
"""


def get_connection(db_path: str = DB_PATH) -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(db_path)
    conn.execute(SCHEMA)
    return conn


def log_trade(
    conn: duckdb.DuckDBPyConnection,
    market_id: str,
    strategy_version: str,
    predicted_prob: float,
    actual_outcome: int,
    regime: str,
    station: str = "KDEN",
    nws_forecast_f: Optional[float] = None,
    app_forecast_f: Optional[float] = None,
    actual_high_f: Optional[float] = None,
    spread_at_entry: Optional[float] = None,
    trade_date: Optional[datetime] = None,
) -> dict:
    """Log a resolved trade to the episodic store."""
    trade_id = str(uuid.uuid4())[:8]
    brier = (predicted_prob - actual_outcome) ** 2
    forecast_error = None
    if nws_forecast_f is not None and actual_high_f is not None:
        forecast_error = nws_forecast_f - actual_high_f

    timestamp = trade_date if trade_date is not None else datetime.now(timezone.utc)

    conn.execute(
        """INSERT INTO trades VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            trade_id,
            market_id,
            strategy_version,
            predicted_prob,
            actual_outcome,
            brier,
            regime,
            station,
            nws_forecast_f,
            app_forecast_f,
            actual_high_f,
            forecast_error,
            spread_at_entry,
            timestamp,
        ],
    )

    return {
        "id": trade_id,
        "brier": brier,
        "regime": regime,
        "strategy_version": strategy_version,
    }


def log_reflection(
    conn: duckdb.DuckDBPyConnection,
    version_before: str,
    version_after: str,
    overall_brier: float,
    failure_pattern: str,
    root_cause: str,
    changes_applied: str,
    frontier_hypothesis: str,
):
    """Log a reflection event."""
    conn.execute(
        "INSERT INTO reflection_log VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            str(uuid.uuid4())[:8],
            datetime.now(timezone.utc),
            version_before,
            version_after,
            overall_brier,
            failure_pattern,
            root_cause,
            changes_applied,
            frontier_hypothesis,
        ],
    )


def log_belief_change(
    conn: duckdb.DuckDBPyConnection,
    strategy_version: str,
    summary: str,
    details: str,
):
    """Log a belief change to the changelog."""
    conn.execute(
        "INSERT INTO beliefs_changelog VALUES (?, ?, ?, ?, ?)",
        [
            str(uuid.uuid4())[:8],
            datetime.now(timezone.utc),
            strategy_version,
            summary,
            details,
        ],
    )


def get_trades(
    conn: duckdb.DuckDBPyConnection,
    window_days: int = 7,
    station: Optional[str] = None,
    as_of: Optional[datetime] = None,
) -> list[dict]:
    """Fetch recent trades within a time window.

    Args:
        as_of: Reference timestamp. If None, uses MAX(timestamp) in the DB.
               For walk-forward backtesting, pass the current simulation date
               so the eval only sees trades up to that point.
    """
    if as_of is not None:
        ref = f"TIMESTAMP '{as_of.strftime('%Y-%m-%d %H:%M:%S')}'"
    else:
        ref = "(SELECT MAX(timestamp) FROM trades)"

    query = f"""
        SELECT * FROM trades
        WHERE timestamp <= {ref}
          AND timestamp > {ref} - INTERVAL '{window_days} days'
    """
    if station:
        query += f" AND station = '{station}'"
    query += " ORDER BY timestamp DESC"

    result = conn.execute(query).fetchdf()
    return result.to_dict("records") if len(result) > 0 else []


def get_all_trades(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """Fetch all trades."""
    result = conn.execute("SELECT * FROM trades ORDER BY timestamp ASC").fetchdf()
    return result.to_dict("records") if len(result) > 0 else []


def get_reflection_log(conn: duckdb.DuckDBPyConnection) -> list[dict]:
    """Fetch all reflection events."""
    result = conn.execute("SELECT * FROM reflection_log ORDER BY timestamp ASC").fetchdf()
    return result.to_dict("records") if len(result) > 0 else []


def get_trade_count(conn: duckdb.DuckDBPyConnection) -> int:
    """Get total number of trades."""
    return conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
