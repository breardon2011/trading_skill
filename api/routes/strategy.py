"""Strategy endpoint."""

import hashlib
from datetime import datetime, timezone
from fastapi import APIRouter

from api.schemas import StrategyResponse
from config import STRATEGY_FILE

router = APIRouter()


@router.get("/strategy", response_model=StrategyResponse)
def get_strategy():
    """Current strategy code and metadata."""
    if not STRATEGY_FILE.exists():
        return StrategyResponse(code="", hash="", last_modified="")

    code = STRATEGY_FILE.read_text()
    s_hash = hashlib.sha256(code.encode()).hexdigest()[:12]
    mtime = STRATEGY_FILE.stat().st_mtime
    last_mod = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat()

    return StrategyResponse(code=code, hash=s_hash, last_modified=last_mod)
