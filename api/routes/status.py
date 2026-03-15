"""Agent status endpoint."""

import hashlib
from fastapi import APIRouter

from api.schemas import AgentStatus
from api.state import evolution_state
from config import STRATEGY_FILE
from research_journal import get_summary_stats, get_best_oos_sharpe

router = APIRouter()


@router.get("/status", response_model=AgentStatus)
def get_status():
    """Current agent state."""
    stats = get_summary_stats()

    s_hash = ""
    if STRATEGY_FILE.exists():
        s_hash = hashlib.sha256(STRATEGY_FILE.read_bytes()).hexdigest()[:12]

    return AgentStatus(
        best_sharpe=get_best_oos_sharpe(),
        experiment_count=stats.get("total", 0),
        passed=stats.get("passed", 0),
        committed=stats.get("committed", 0),
        pass_rate=stats.get("pass_rate", 0),
        is_running=evolution_state.status == "running",
        current_task_id=evolution_state.current_task_id,
        phase=evolution_state.phase or None,
        strategy_hash=s_hash or None,
    )
