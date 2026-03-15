"""Steering endpoint — update program.md research direction."""

from fastapi import APIRouter

from api.schemas import SteerRequest, SteerResponse
from config import PROGRAM_FILE

router = APIRouter()


@router.post("/steer", response_model=SteerResponse)
def update_steering(req: SteerRequest):
    """Update the agent's research direction (program.md)."""
    previous = ""
    if PROGRAM_FILE.exists():
        previous = PROGRAM_FILE.read_text()

    PROGRAM_FILE.write_text(req.content)

    return SteerResponse(previous=previous, updated=req.content)


@router.get("/steer")
def get_steering():
    """Get current research direction."""
    if not PROGRAM_FILE.exists():
        return {"content": ""}
    return {"content": PROGRAM_FILE.read_text()}
