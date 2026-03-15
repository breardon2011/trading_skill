"""Pydantic request/response models for the API."""

from pydantic import BaseModel, Field
from typing import Optional


# --- Evolution ---

class EvolveRequest(BaseModel):
    cities: list[str] = Field(default=["NYC", "CHI"], description="City codes to trade")
    max_iterations: int = Field(default=10, ge=1, le=100)
    lookback_days: int = Field(default=365, ge=30, le=730)


class EvolveResponse(BaseModel):
    task_id: str
    status: str = "accepted"
    message: str = "Evolution started"


class EvolveStatus(BaseModel):
    task_id: str
    status: str  # running, completed, failed, cancelled
    current_iteration: int = 0
    max_iterations: int = 0
    current_experiment: int = 0
    phase: str = ""
    best_sharpe: float = -999.0
    last_hypothesis: Optional[str] = None
    last_result: Optional[str] = None  # COMMITTED / REVERTED
    started_at: Optional[str] = None
    elapsed_seconds: float = 0
    error: Optional[str] = None
    iterations_log: list[dict] = Field(default_factory=list)


# --- Status ---

class AgentStatus(BaseModel):
    best_sharpe: float
    experiment_count: int
    passed: int
    committed: int
    pass_rate: float
    is_running: bool
    current_task_id: Optional[str] = None
    phase: Optional[str] = None
    strategy_hash: Optional[str] = None


# --- Strategy ---

class StrategyResponse(BaseModel):
    code: str
    hash: str
    last_modified: str


# --- Experiments ---

class ExperimentSummary(BaseModel):
    exp_id: int
    timestamp: str
    strategy_hash: str
    city: str
    is_accuracy: float
    is_sharpe: float
    is_trades: int
    oos_accuracy: float
    oos_sharpe: float
    oos_trades: int
    oos_edge: float
    oos_pnl: float
    oos_brier: float
    passed: bool
    committed: bool
    pitfalls: str
    notes: str


class ExperimentDetail(ExperimentSummary):
    strategy_code: Optional[str] = None
    backtest_results: Optional[dict] = None


# --- Reflections ---

class ReflectionEntry(BaseModel):
    exp_num: int
    title: str
    verdict: str
    body: str


# --- Steer ---

class SteerRequest(BaseModel):
    content: str = Field(description="New research direction in plain English")


class SteerResponse(BaseModel):
    previous: str
    updated: str


# --- Cities ---

class CityInfo(BaseModel):
    code: str
    name: str
    nws_station: str
    lat: float
    lon: float
    kalshi_high: str
    kalshi_low: str
    timezone: str
