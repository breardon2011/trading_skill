"""Shared evolution state singleton. Thread-safe."""

import threading
from datetime import datetime, timezone
from typing import Optional


class EvolutionState:
    def __init__(self):
        self.lock = threading.Lock()
        self.current_task_id: Optional[str] = None
        self.status: str = "idle"  # idle, running, completed, failed, cancelled
        self.current_iteration: int = 0
        self.max_iterations: int = 0
        self.current_experiment: int = 0
        self.phase: str = ""
        self.best_sharpe: float = -999.0
        self.last_hypothesis: Optional[str] = None
        self.last_result: Optional[str] = None
        self.started_at: Optional[datetime] = None
        self.error: Optional[str] = None
        self.cancel_requested: bool = False
        self.iterations_log: list[dict] = []

    def reset(self, task_id: str, max_iterations: int):
        self.current_task_id = task_id
        self.status = "running"
        self.current_iteration = 0
        self.max_iterations = max_iterations
        self.current_experiment = 0
        self.phase = ""
        self.last_hypothesis = None
        self.last_result = None
        self.started_at = datetime.now(timezone.utc)
        self.error = None
        self.cancel_requested = False
        self.iterations_log = []

    def elapsed_seconds(self) -> float:
        if self.started_at is None:
            return 0
        return (datetime.now(timezone.utc) - self.started_at).total_seconds()

    def to_dict(self) -> dict:
        return {
            "task_id": self.current_task_id or "",
            "status": self.status,
            "current_iteration": self.current_iteration,
            "max_iterations": self.max_iterations,
            "current_experiment": self.current_experiment,
            "phase": self.phase,
            "best_sharpe": self.best_sharpe,
            "last_hypothesis": self.last_hypothesis,
            "last_result": self.last_result,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "elapsed_seconds": round(self.elapsed_seconds(), 1),
            "error": self.error,
            "iterations_log": self.iterations_log[-20:],  # last 20
        }


# Module-level singleton
evolution_state = EvolutionState()
