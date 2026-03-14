"""
Configuration for Climate Trading Agent.
Cities, API endpoints, evaluation thresholds, and paths.
"""

from pathlib import Path

# --- Paths ---
PROJECT_DIR = Path(__file__).parent
DATA_CACHE_DIR = PROJECT_DIR / "data_cache"
RESULTS_DIR = PROJECT_DIR / "results"
JOURNAL_FILE = PROJECT_DIR / "JOURNAL.md"
HEARTBEAT_FILE = PROJECT_DIR / "HEARTBEAT.md"
STRATEGY_FILE = PROJECT_DIR / "strategy.py"
EXPERIMENT_LOG = PROJECT_DIR / "experiment_log.tsv"

# --- Target Cities ---
# Each city: NWS station ID, lat/lon, Kalshi ticker prefixes
CITIES = {
    "NYC": {
        "name": "New York City",
        "nws_station": "KNYC",
        "nws_gridpoint": ("OKX", 33, 37),  # office, gridX, gridY
        "lat": 40.7128,
        "lon": -73.9352,  # Central Park adjusted
        "kalshi_high": "KXHIGHTNYCM",
        "kalshi_low": "KXLOWTNYCM",
        "timezone": "America/New_York",
    },
    "CHI": {
        "name": "Chicago",
        "nws_station": "KORD",
        "nws_gridpoint": ("LOT", 65, 76),
        "lat": 41.8781,
        "lon": -87.6298,
        "kalshi_high": "KXHIGHTCHIM",
        "kalshi_low": "KXLOWTCHIM",
        "timezone": "America/Chicago",
    },
    "LAX": {
        "name": "Los Angeles",
        "nws_station": "KLAX",
        "nws_gridpoint": ("LOX", 149, 48),
        "lat": 34.0522,
        "lon": -118.2437,
        "kalshi_high": "KXHIGHTLAXM",
        "kalshi_low": "KXLOWTLAXM",
        "timezone": "America/Los_Angeles",
    },
    "MIA": {
        "name": "Miami",
        "nws_station": "KMIA",
        "nws_gridpoint": ("MFL", 75, 56),
        "lat": 25.7617,
        "lon": -80.1918,
        "kalshi_high": "KXHIGHTMIAM",
        "kalshi_low": "KXLOWTMIAM",
        "timezone": "America/New_York",
    },
    "HOU": {
        "name": "Houston",
        "nws_station": "KIAH",
        "nws_gridpoint": ("HGX", 65, 97),
        "lat": 29.7604,
        "lon": -95.3698,
        "kalshi_high": "KXHIGHTHOUM",
        "kalshi_low": "KXLOWTHOUM",
        "timezone": "America/Chicago",
    },
    "PHX": {
        "name": "Phoenix",
        "nws_station": "KPHX",
        "nws_gridpoint": ("PSR", 159, 57),
        "lat": 33.4484,
        "lon": -112.0740,
        "kalshi_high": "KXHIGHTPHXM",
        "kalshi_low": "KXLOWTPHXM",
        "timezone": "America/Phoenix",
    },
    "DEN": {
        "name": "Denver",
        "nws_station": "KDEN",
        "nws_gridpoint": ("BOU", 62, 60),
        "lat": 39.7392,
        "lon": -104.9903,
        "kalshi_high": "KXHIGHTDENM",
        "kalshi_low": "KXLOWTDENM",
        "timezone": "America/Denver",
    },
    "ATL": {
        "name": "Atlanta",
        "nws_station": "KATL",
        "nws_gridpoint": ("FFC", 50, 86),
        "lat": 33.7490,
        "lon": -84.3880,
        "kalshi_high": "KXHIGHTATLM",
        "kalshi_low": "KXLOWTATLM",
        "timezone": "America/New_York",
    },
    "AUS": {
        "name": "Austin",
        "nws_station": "KAUS",
        "nws_gridpoint": ("EWX", 156, 91),
        "lat": 30.2672,
        "lon": -97.7431,
        "kalshi_high": "KXHIGHAUS",
        "kalshi_low": "KXLOWTAUSM",
        "timezone": "America/Chicago",
    },
    "PHIL": {
        "name": "Philadelphia",
        "nws_station": "KPHL",
        "nws_gridpoint": ("PHI", 49, 75),
        "lat": 39.9526,
        "lon": -75.1652,
        "kalshi_high": "KXHIGHPHIL",
        "kalshi_low": "KXLOWTPHIM",
        "timezone": "America/New_York",
    },
}

# --- API Endpoints ---
NWS_API_BASE = "https://api.weather.gov"
OPEN_METEO_BASE = "https://api.open-meteo.com/v1"
OPEN_METEO_HISTORICAL = "https://archive-api.open-meteo.com/v1/archive"
KALSHI_BASE_URL = "https://api.elections.kalshi.com/trade-api/v2"

# --- Evaluation Thresholds (climate-adapted) ---
EVAL_THRESHOLDS = {
    "min_oos_trades": 10,           # Need some trades but not too many
    "min_oos_accuracy": 0.0,        # Don't gate on accuracy (multi-bucket makes this misleading)
    "min_oos_edge_pct": 0.0,        # Edge is good but not a hard gate
    "max_oos_drawdown_pct": 60.0,
    "min_oos_sharpe": 0.0,          # Positive Sharpe = pass
    "max_brier_score": 1.0,         # Don't gate on Brier (multi-bucket makes it high)
    "min_is_oos_ratio": 0.2,        # OOS perf must be >= 20% of IS (anti-overfit)
}

# --- Cache TTLs (seconds) ---
CACHE_TTL_HISTORICAL = 86400    # 24h for historical data
CACHE_TTL_FORECAST = 3600       # 1h for forecasts
CACHE_TTL_MARKET = 300          # 5min for live market data

# --- Kalshi Fee ---
KALSHI_FEE_PCT = 7.0  # 7% taker fee (actually per-contract but simplified)

# --- ML Training ---
TRAIN_TIMEOUT_SEC = 30  # Max seconds for strategy train() to execute
PROGRAM_FILE = PROJECT_DIR / "program.md"  # Karpathy-style steering file

# --- Claude Model ---
DEFAULT_MODEL = "claude-sonnet-4-20250514"
