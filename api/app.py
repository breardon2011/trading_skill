"""FastAPI application factory."""

import sys
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env", override=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown."""
    from research_journal import init_journal, init_experiment_log
    init_journal()
    init_experiment_log()
    yield
    # Shutdown: signal cancel to any running evolution
    from api.state import evolution_state
    evolution_state.cancel_requested = True


app = FastAPI(
    title="Climate Trading Agent API",
    description="Self-improving Kalshi climate trading agent with autonomous strategy evolution",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routes
from api.routes import evolve, status, strategy, experiments, reflections, steer, cities, markets, predict

app.include_router(evolve.router, tags=["Evolution"])
app.include_router(status.router, tags=["Status"])
app.include_router(strategy.router, tags=["Strategy"])
app.include_router(experiments.router, tags=["Experiments"])
app.include_router(reflections.router, tags=["Reflections"])
app.include_router(steer.router, tags=["Steering"])
app.include_router(cities.router, tags=["Cities"])
app.include_router(markets.router, tags=["Markets"])
app.include_router(predict.router, tags=["Predict"])


@app.get("/", tags=["Health"])
def root():
    return {
        "name": "Climate Trading Agent API",
        "version": "1.0.0",
        "docs": "/docs",
    }


@app.get("/health", tags=["Health"])
def health():
    from api.state import evolution_state
    return {
        "status": "ok",
        "agent_status": evolution_state.status,
    }
