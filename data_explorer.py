"""
Weather Data Discovery & Fetching.
NWS, Open-Meteo, NOAA data sources with file-based caching.
"""

import os
import json
import time
import requests
from datetime import datetime, timedelta, date
from pathlib import Path
from typing import Optional, Dict, List

from config import (
    NWS_API_BASE, OPEN_METEO_BASE, OPEN_METEO_HISTORICAL,
    DATA_CACHE_DIR, CACHE_TTL_HISTORICAL, CACHE_TTL_FORECAST, CITIES,
)

# NWS requires a User-Agent
NWS_HEADERS = {
    "User-Agent": "(climate-trading-agent, contact@example.com)",
    "Accept": "application/geo+json",
}


# =============================================================================
# CACHING
# =============================================================================

def _cached_fetch(cache_key: str, url: str, headers: Optional[Dict] = None,
                  ttl: int = CACHE_TTL_HISTORICAL, timeout: int = 15) -> dict:
    """Fetch URL with file-based caching."""
    DATA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = DATA_CACHE_DIR / f"{cache_key}.json"

    if cache_path.exists():
        age = time.time() - cache_path.stat().st_mtime
        if age < ttl:
            try:
                return json.loads(cache_path.read_text())
            except json.JSONDecodeError:
                pass

    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        cache_path.write_text(json.dumps(data))
        return data
    except Exception as e:
        if cache_path.exists():
            try:
                return json.loads(cache_path.read_text())
            except json.JSONDecodeError:
                pass
        print(f"  [data_explorer] {cache_key} fetch failed: {e}")
        return {}


# =============================================================================
# NWS API (api.weather.gov) - Free, no auth
# =============================================================================

def fetch_nws_forecast(city: str) -> Dict:
    """
    Get NWS point forecast for a city.
    Returns 7-day forecast with high/low temps.
    """
    city_info = CITIES.get(city)
    if not city_info:
        return {}
    office, grid_x, grid_y = city_info["nws_gridpoint"]
    url = f"{NWS_API_BASE}/gridpoints/{office}/{grid_x},{grid_y}/forecast"
    cache_key = f"nws_forecast_{city}"
    return _cached_fetch(cache_key, url, headers=NWS_HEADERS, ttl=CACHE_TTL_FORECAST)


def fetch_nws_hourly(city: str) -> Dict:
    """Get NWS hourly forecast for a city."""
    city_info = CITIES.get(city)
    if not city_info:
        return {}
    office, grid_x, grid_y = city_info["nws_gridpoint"]
    url = f"{NWS_API_BASE}/gridpoints/{office}/{grid_x},{grid_y}/forecast/hourly"
    cache_key = f"nws_hourly_{city}"
    return _cached_fetch(cache_key, url, headers=NWS_HEADERS, ttl=CACHE_TTL_FORECAST)


def fetch_nws_observations(city: str, limit: int = 24) -> List[Dict]:
    """Get recent weather observations from NWS station."""
    city_info = CITIES.get(city)
    if not city_info:
        return []
    station = city_info["nws_station"]
    url = f"{NWS_API_BASE}/stations/{station}/observations?limit={limit}"
    cache_key = f"nws_obs_{city}"
    data = _cached_fetch(cache_key, url, headers=NWS_HEADERS, ttl=CACHE_TTL_FORECAST)
    features = data.get("features", [])
    observations = []
    for f in features:
        props = f.get("properties", {})
        temp_c = props.get("temperature", {}).get("value")
        temp_f = (temp_c * 9 / 5 + 32) if temp_c is not None else None
        observations.append({
            "timestamp": props.get("timestamp"),
            "temp_f": round(temp_f, 1) if temp_f is not None else None,
            "temp_c": temp_c,
            "humidity": props.get("relativeHumidity", {}).get("value"),
            "wind_speed_mph": props.get("windSpeed", {}).get("value"),
            "wind_direction": props.get("windDirection", {}).get("value"),
            "description": props.get("textDescription"),
        })
    return observations


def fetch_nws_alerts(city: str) -> List[Dict]:
    """Get active weather alerts for a city's area."""
    city_info = CITIES.get(city)
    if not city_info:
        return []
    lat, lon = city_info["lat"], city_info["lon"]
    url = f"{NWS_API_BASE}/alerts/active?point={lat},{lon}"
    cache_key = f"nws_alerts_{city}"
    data = _cached_fetch(cache_key, url, headers=NWS_HEADERS, ttl=CACHE_TTL_FORECAST)
    alerts = []
    for f in data.get("features", []):
        props = f.get("properties", {})
        alerts.append({
            "event": props.get("event"),
            "severity": props.get("severity"),
            "headline": props.get("headline"),
            "onset": props.get("onset"),
            "expires": props.get("expires"),
        })
    return alerts


def parse_nws_high_low(forecast_data: Dict, target_date: Optional[date] = None) -> Dict:
    """
    Extract high/low temperature from NWS forecast for a specific date.
    Returns {"high": float, "low": float, "date": str} or empty dict.
    """
    if target_date is None:
        target_date = date.today()

    periods = forecast_data.get("properties", {}).get("periods", [])
    high = None
    low = None
    target_str = target_date.isoformat()

    for p in periods:
        start = p.get("startTime", "")
        if target_str not in start:
            continue
        temp = p.get("temperature")
        if temp is None:
            continue
        if p.get("isDaytime", True):
            high = temp
        else:
            low = temp

    if high is not None or low is not None:
        return {"high": high, "low": low, "date": target_str}
    return {}


# =============================================================================
# OPEN-METEO (free, no auth)
# =============================================================================

def fetch_open_meteo_forecast(city: str) -> Dict:
    """
    Get Open-Meteo forecast: hourly temps, daily high/low for 7 days.
    """
    city_info = CITIES.get(city)
    if not city_info:
        return {}
    lat, lon = city_info["lat"], city_info["lon"]
    url = (
        f"{OPEN_METEO_BASE}/forecast"
        f"?latitude={lat}&longitude={lon}"
        f"&hourly=temperature_2m,relative_humidity_2m,wind_speed_10m,cloud_cover"
        f"&daily=temperature_2m_max,temperature_2m_min,precipitation_sum"
        f"&temperature_unit=fahrenheit"
        f"&wind_speed_unit=mph"
        f"&timezone=auto"
        f"&forecast_days=7"
    )
    cache_key = f"openmeteo_forecast_{city}"
    return _cached_fetch(cache_key, url, ttl=CACHE_TTL_FORECAST)


def fetch_open_meteo_historical(city: str, start_date: str, end_date: str) -> Dict:
    """
    Get Open-Meteo historical weather data.
    Dates in YYYY-MM-DD format.
    """
    city_info = CITIES.get(city)
    if not city_info:
        return {}
    lat, lon = city_info["lat"], city_info["lon"]
    url = (
        f"{OPEN_METEO_HISTORICAL}"
        f"?latitude={lat}&longitude={lon}"
        f"&start_date={start_date}&end_date={end_date}"
        f"&daily=temperature_2m_max,temperature_2m_min,precipitation_sum,"
        f"wind_speed_10m_max,wind_direction_10m_dominant"
        f"&temperature_unit=fahrenheit"
        f"&wind_speed_unit=mph"
        f"&timezone=auto"
    )
    cache_key = f"openmeteo_hist_{city}_{start_date}_{end_date}"
    return _cached_fetch(cache_key, url, ttl=CACHE_TTL_HISTORICAL)


def fetch_climate_normals(city: str) -> Dict:
    """
    Approximate climate normals using Open-Meteo historical data.
    Fetches 5 years of data and computes monthly averages.
    """
    city_info = CITIES.get(city)
    if not city_info:
        return {}

    cache_key = f"climate_normals_{city}"
    cache_path = DATA_CACHE_DIR / f"{cache_key}.json"
    if cache_path.exists():
        age = time.time() - cache_path.stat().st_mtime
        if age < CACHE_TTL_HISTORICAL * 30:  # 30-day cache for normals
            try:
                return json.loads(cache_path.read_text())
            except json.JSONDecodeError:
                pass

    # Fetch 5 years of historical daily data
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=365 * 5)
    data = fetch_open_meteo_historical(city, start.isoformat(), end.isoformat())

    daily = data.get("daily", {})
    dates = daily.get("time", [])
    highs = daily.get("temperature_2m_max", [])
    lows = daily.get("temperature_2m_min", [])

    if not dates:
        return {}

    # Compute monthly normals
    import numpy as np
    monthly = {}
    for i, d in enumerate(dates):
        month = d[:7]  # YYYY-MM
        month_num = int(d[5:7])
        if month_num not in monthly:
            monthly[month_num] = {"highs": [], "lows": []}
        if i < len(highs) and highs[i] is not None:
            monthly[month_num]["highs"].append(highs[i])
        if i < len(lows) and lows[i] is not None:
            monthly[month_num]["lows"].append(lows[i])

    normals = {}
    for month_num, vals in monthly.items():
        normals[month_num] = {
            "avg_high": round(float(np.mean(vals["highs"])), 1) if vals["highs"] else None,
            "avg_low": round(float(np.mean(vals["lows"])), 1) if vals["lows"] else None,
            "std_high": round(float(np.std(vals["highs"])), 1) if vals["highs"] else None,
            "std_low": round(float(np.std(vals["lows"])), 1) if vals["lows"] else None,
            "sample_size": len(vals["highs"]),
        }

    result = {"city": city, "normals": normals, "computed_at": datetime.utcnow().isoformat()}
    DATA_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(result))
    return result


# =============================================================================
# AGGREGATE: Get all weather data for a city/date
# =============================================================================

def get_weather_data(city: str, target_date: Optional[date] = None) -> Dict:
    """
    Fetch all available weather data for a city.
    Returns a unified dict the strategy can consume.
    """
    if target_date is None:
        target_date = date.today()

    # NWS forecast
    nws_forecast = fetch_nws_forecast(city)
    nws_parsed = parse_nws_high_low(nws_forecast, target_date)

    # Open-Meteo forecast
    om_forecast = fetch_open_meteo_forecast(city)
    om_daily = om_forecast.get("daily", {})
    om_dates = om_daily.get("time", [])
    om_high = None
    om_low = None
    target_str = target_date.isoformat()
    if target_str in om_dates:
        idx = om_dates.index(target_str)
        highs = om_daily.get("temperature_2m_max", [])
        lows = om_daily.get("temperature_2m_min", [])
        om_high = highs[idx] if idx < len(highs) else None
        om_low = lows[idx] if idx < len(lows) else None

    # NWS observations
    observations = fetch_nws_observations(city, limit=6)

    # Alerts
    alerts = fetch_nws_alerts(city)

    # Climate normals
    normals = fetch_climate_normals(city)
    month_num = target_date.month
    month_normals = normals.get("normals", {}).get(str(month_num), normals.get("normals", {}).get(month_num, {}))

    return {
        "city": city,
        "target_date": target_str,
        "nws_forecast": {
            "high": nws_parsed.get("high"),
            "low": nws_parsed.get("low"),
        },
        "open_meteo_forecast": {
            "high": om_high,
            "low": om_low,
        },
        "recent_observations": observations[:3],
        "active_alerts": alerts,
        "climate_normals": month_normals,
        "fetched_at": datetime.utcnow().isoformat(),
    }


# =============================================================================
# HISTORICAL: Build dataset for backtesting
# =============================================================================

def build_historical_dataset(city: str, start_date: str, end_date: str) -> List[Dict]:
    """
    Build a historical dataset of daily weather data for backtesting.
    Returns list of {date, actual_high, actual_low, ...} from Open-Meteo archive.
    """
    data = fetch_open_meteo_historical(city, start_date, end_date)
    daily = data.get("daily", {})
    dates = daily.get("time", [])
    highs = daily.get("temperature_2m_max", [])
    lows = daily.get("temperature_2m_min", [])
    precip = daily.get("precipitation_sum", [])
    wind = daily.get("wind_speed_10m_max", [])

    records = []
    for i, d in enumerate(dates):
        records.append({
            "date": d,
            "actual_high": highs[i] if i < len(highs) else None,
            "actual_low": lows[i] if i < len(lows) else None,
            "precipitation": precip[i] if i < len(precip) else None,
            "max_wind": wind[i] if i < len(wind) else None,
        })
    return records


if __name__ == "__main__":
    print("Testing data_explorer...")

    for city in ["NYC", "CHI"]:
        print(f"\n--- {city} ---")
        weather = get_weather_data(city)
        print(f"  NWS forecast: high={weather['nws_forecast']['high']}, low={weather['nws_forecast']['low']}")
        print(f"  Open-Meteo:   high={weather['open_meteo_forecast']['high']}, low={weather['open_meteo_forecast']['low']}")
        print(f"  Normals:      {weather['climate_normals']}")
        print(f"  Alerts:       {len(weather['active_alerts'])} active")
