"""
P1 — Data Ingestion: NWS ASOS poller + Kalshi market poller.
Fetches real weather observations and Kalshi market resolutions.
"""

import requests
import json
import os
from datetime import datetime, timedelta, timezone
from typing import Optional


# Iowa Environmental Mesonet — free ASOS data, no auth required
IEM_ASOS_URL = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"

# Kalshi API
KALSHI_API_BASE = "https://api.elections.kalshi.com/trade-api/v2"


def fetch_nws_observations(station: str = "DEN", hours: int = 48) -> list[dict]:
    """Fetch recent ASOS observations from IEM for a given station."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=hours)

    params = {
        "station": station,
        "data": "tmpf,dwpf,drct,sknt,skyc1,skyc2,p01i",
        "tz": "UTC",
        "format": "json",
        "latlon": "no",
        "elev": "no",
        "year1": start.year,
        "month1": start.month,
        "day1": start.day,
        "hour1": start.hour,
        "year2": end.year,
        "month2": end.month,
        "day2": end.day,
        "hour2": end.hour,
    }

    resp = requests.get(IEM_ASOS_URL, params=params, timeout=30)
    resp.raise_for_status()

    # IEM returns CSV by default with json format param; parse accordingly
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else _parse_iem_csv(resp.text)
    return data


def _parse_iem_csv(text: str) -> list[dict]:
    """Parse IEM CSV response into list of dicts."""
    lines = text.strip().split("\n")
    if len(lines) < 2:
        return []
    # skip comment lines starting with #
    lines = [l for l in lines if not l.startswith("#")]
    if not lines:
        return []
    headers = lines[0].split(",")
    records = []
    for line in lines[1:]:
        vals = line.split(",")
        if len(vals) == len(headers):
            record = {}
            for h, v in zip(headers, vals):
                h = h.strip()
                v = v.strip()
                if v == "M" or v == "":
                    record[h] = None
                else:
                    try:
                        record[h] = float(v)
                    except ValueError:
                        record[h] = v
            records.append(record)
    return records


def fetch_daily_high(station: str = "DEN", date_str: Optional[str] = None) -> Optional[float]:
    """Fetch the actual daily high temperature for a station on a given date."""
    if date_str is None:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    dt = datetime.strptime(date_str, "%Y-%m-%d")
    next_day = dt + timedelta(days=1)

    params = {
        "station": station,
        "data": "max_tmpf",
        "tz": "UTC",
        "format": "json",
        "latlon": "no",
        "elev": "no",
        "year1": dt.year, "month1": dt.month, "day1": dt.day, "hour1": 0,
        "year2": next_day.year, "month2": next_day.month, "day2": next_day.day, "hour2": 0,
    }

    resp = requests.get(IEM_ASOS_URL, params=params, timeout=30)
    resp.raise_for_status()

    obs = _parse_iem_csv(resp.text)
    if not obs:
        return None

    temps = [o.get("max_tmpf") or o.get("tmpf") for o in obs if (o.get("max_tmpf") or o.get("tmpf")) is not None]
    return max(temps) if temps else None


def fetch_historical_daily_highs(station: str = "DEN", days: int = 90) -> list[dict]:
    """Fetch daily high temps for the past N days. Used for backfill.

    For large requests (>90 days), fetches in 90-day chunks to avoid
    timeouts from the IEM ASOS API. Supports multi-year pulls.
    """
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)

    CHUNK_DAYS = 90
    daily = {}

    chunk_start = start
    chunk_num = 0
    total_chunks = (days + CHUNK_DAYS - 1) // CHUNK_DAYS

    while chunk_start < end:
        chunk_end = min(chunk_start + timedelta(days=CHUNK_DAYS), end)
        chunk_num += 1

        if days > CHUNK_DAYS:
            print(f"  Fetching chunk {chunk_num}/{total_chunks}: "
                  f"{chunk_start.strftime('%Y-%m-%d')} → {chunk_end.strftime('%Y-%m-%d')}")

        params = {
            "station": station,
            "data": "tmpf",
            "tz": "UTC",
            "format": "json",
            "latlon": "no",
            "elev": "no",
            "year1": chunk_start.year, "month1": chunk_start.month,
            "day1": chunk_start.day, "hour1": 0,
            "year2": chunk_end.year, "month2": chunk_end.month,
            "day2": chunk_end.day, "hour2": chunk_end.hour,
        }

        try:
            resp = requests.get(IEM_ASOS_URL, params=params, timeout=120)
            resp.raise_for_status()
            obs = _parse_iem_csv(resp.text)

            for o in obs:
                valid = o.get("valid", "")
                if not valid:
                    continue
                date_key = valid[:10]  # YYYY-MM-DD
                tmpf = o.get("tmpf")
                if tmpf is not None:
                    if date_key not in daily or tmpf > daily[date_key]["actual_high_f"]:
                        daily[date_key] = {
                            "date": date_key,
                            "actual_high_f": tmpf,
                            "station": station,
                        }
        except Exception as e:
            print(f"  Warning: chunk {chunk_num} failed: {e}")

        chunk_start = chunk_end

    return sorted(daily.values(), key=lambda x: x["date"])


def fetch_kalshi_weather_markets(api_key: str, status: str = "finalized", limit: int = 50) -> list[dict]:
    """Fetch weather markets from Kalshi API."""
    headers = {"Authorization": f"Bearer {api_key}"}
    params = {
        "status": status,
        "series_ticker": "KXHIGHNY",  # temperature markets
        "limit": limit,
    }

    resp = requests.get(
        f"{KALSHI_API_BASE}/markets",
        headers=headers,
        params=params,
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json().get("markets", [])


def get_nws_forecast_high(station: str = "DEN") -> Optional[float]:
    """Get NWS point forecast for daily high temp.
    Uses the NWS API (api.weather.gov) which is free and requires no auth.
    """
    # Station to lat/lon mapping for NWS grid lookup
    STATION_COORDS = {
        "DEN": (39.8561, -104.6737),
        "AUS": (30.1945, -97.6699),
        "ORD": (41.9742, -87.9073),
    }

    lat, lon = STATION_COORDS.get(station, STATION_COORDS["DEN"])

    # Step 1: Get grid point
    resp = requests.get(
        f"https://api.weather.gov/points/{lat},{lon}",
        headers={"User-Agent": "trading_skill_hackathon"},
        timeout=15,
    )
    resp.raise_for_status()
    forecast_url = resp.json()["properties"]["forecast"]

    # Step 2: Get forecast
    resp = requests.get(
        forecast_url,
        headers={"User-Agent": "trading_skill_hackathon"},
        timeout=15,
    )
    resp.raise_for_status()

    periods = resp.json()["properties"]["periods"]
    for p in periods:
        if p.get("isDaytime", False):
            return float(p["temperature"])

    return None


if __name__ == "__main__":
    # Quick test
    print("Fetching KDEN observations...")
    obs = fetch_nws_observations("DEN", hours=24)
    print(f"  Got {len(obs)} observations")

    print("Fetching NWS forecast high...")
    forecast = get_nws_forecast_high("DEN")
    print(f"  Forecast high: {forecast}°F")

    print("Fetching historical daily highs (last 90 days)...")
    highs = fetch_historical_daily_highs("DEN", days=90)
    print(f"  Got {len(highs)} daily records")
    if highs:
        print(f"  Latest: {highs[-1]}")
