"""Evolution endpoints: start, poll, cancel."""

import uuid
import time
from fastapi import APIRouter, HTTPException

from api.schemas import EvolveRequest, EvolveResponse, EvolveStatus
from api.state import evolution_state
from api.evolution_runner import start_evolution_thread
from config import CITIES

router = APIRouter()


@router.post("/evolve", response_model=EvolveResponse)
def start_evolution(req: EvolveRequest):
    """Start a new evolution run in the background."""
    for city in req.cities:
        if city not in CITIES:
            raise HTTPException(400, f"Unknown city '{city}'. Available: {list(CITIES.keys())}")

    task_id = str(uuid.uuid4())[:8]

    # Pre-set the task_id on the state BEFORE starting the thread
    # so polls don't 404 during the race window
    evolution_state.current_task_id = task_id
    evolution_state.status = "starting"
    evolution_state.max_iterations = req.max_iterations

    started = start_evolution_thread(
        task_id=task_id,
        cities=req.cities,
        max_iterations=req.max_iterations,
        lookback_days=req.lookback_days,
    )

    if not started:
        raise HTTPException(
            409,
            detail=f"Evolution already running (task: {evolution_state.current_task_id})"
        )

    return EvolveResponse(task_id=task_id)


@router.get("/evolve/latest", response_model=EvolveStatus)
def get_latest_evolution():
    """Get status of the most recent evolution run (no task_id needed)."""
    if evolution_state.current_task_id is None:
        raise HTTPException(404, "No evolution has been run yet")
    return EvolveStatus(**evolution_state.to_dict())


@router.get("/evolve/{task_id}", response_model=EvolveStatus)
def get_evolution_status(task_id: str):
    """Poll status of an evolution run."""
    # Accept the task_id even after completion/failure
    if evolution_state.current_task_id != task_id:
        raise HTTPException(404, f"Unknown task ID: {task_id}. Latest: {evolution_state.current_task_id}")

    return EvolveStatus(**evolution_state.to_dict())


@router.delete("/evolve/{task_id}")
def cancel_evolution(task_id: str):
    """Cancel a running evolution."""
    if evolution_state.current_task_id != task_id:
        raise HTTPException(404, f"Unknown task ID: {task_id}")

    if evolution_state.status not in ("running", "starting"):
        raise HTTPException(400, f"Evolution is not running (status: {evolution_state.status})")

    evolution_state.cancel_requested = True
    return {"message": "Cancel requested", "task_id": task_id}
