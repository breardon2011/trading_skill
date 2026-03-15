"""Live Kalshi market data endpoint."""

from fastapi import APIRouter, HTTPException

from config import CITIES

router = APIRouter()

# Lazy-loaded client
_kalshi_client = None


def _get_client():
    global _kalshi_client
    if _kalshi_client is None:
        try:
            from kalshi_client import KalshiClimateClient
            _kalshi_client = KalshiClimateClient()
        except Exception as e:
            raise HTTPException(503, f"Kalshi client not available: {e}")
    return _kalshi_client


@router.get("/markets/{city}")
def get_markets(city: str):
    """Get live Kalshi climate market data for a city."""
    city = city.upper()
    if city not in CITIES:
        raise HTTPException(400, f"Unknown city '{city}'. Available: {list(CITIES.keys())}")

    client = _get_client()

    try:
        prices = client.get_current_climate_prices(city)
        return {
            "city": city,
            "city_name": CITIES[city]["name"],
            "contracts": prices,
        }
    except Exception as e:
        raise HTTPException(502, f"Failed to fetch Kalshi data: {e}")
