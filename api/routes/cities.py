"""Cities endpoint."""

from fastapi import APIRouter

from api.schemas import CityInfo
from config import CITIES

router = APIRouter()


@router.get("/cities", response_model=list[CityInfo])
def list_cities():
    """List available cities for trading."""
    return [
        CityInfo(
            code=code,
            name=info["name"],
            nws_station=info["nws_station"],
            lat=info["lat"],
            lon=info["lon"],
            kalshi_high=info["kalshi_high"],
            kalshi_low=info["kalshi_low"],
            timezone=info["timezone"],
        )
        for code, info in CITIES.items()
    ]
