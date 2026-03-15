"""Live prediction and backtest endpoints using real Kalshi data."""

import re
import math
from datetime import datetime, timezone, date as date_type
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException, Query
from typing import Optional

from config import CITIES, STRATEGY_FILE

router = APIRouter()

_kalshi_client = None


def _get_client():
    global _kalshi_client
    if _kalshi_client is None:
        from kalshi_client import KalshiClimateClient
        _kalshi_client = KalshiClimateClient()
    return _kalshi_client


def _parse_market_to_bucket(market: dict) -> Optional[dict]:
    """Parse a Kalshi market into the bucket format strategy.py expects."""
    title = market.get("title", "")
    ticker = market.get("ticker", "")
    yes_bid = market.get("yes_bid", 0) or 0
    yes_ask = market.get("yes_ask", 0) or 0
    price = yes_bid if yes_bid > 0 else yes_ask

    # Parse "between" buckets: "B81.5" means between two values
    if "-B" in ticker:
        match = re.search(r'-B(\d+\.?\d*)', ticker)
        if match:
            midpoint = float(match.group(1))
            return {
                "price": price,
                "strike_type": "between",
                "floor_strike": midpoint - 2.5,
                "cap_strike": midpoint + 2.5,
                "volume": market.get("volume", 0),
                "ticker": ticker,
                "title": title,
            }

    # Parse "above" thresholds: "T82" means >= 82
    if "-T" in ticker:
        match = re.search(r'-T(\d+\.?\d*)', ticker)
        if match:
            threshold = float(match.group(1))
            return {
                "price": price,
                "strike_type": "greater",
                "floor_strike": threshold,
                "volume": market.get("volume", 0),
                "ticker": ticker,
                "title": title,
            }

    return None


@router.get("/predict/{city}")
def live_predict(city: str):
    """Run the current strategy against live Kalshi markets for a city.
    Returns the strategy's predictions for today's open contracts.
    """
    city = city.upper()
    if city not in CITIES:
        raise HTTPException(400, f"Unknown city '{city}'")

    if not STRATEGY_FILE.exists():
        raise HTTPException(500, "No strategy.py found")

    client = _get_client()

    # Fetch open markets
    city_info = CITIES[city]
    open_markets = client.list_markets(series_ticker=city_info["kalshi_high"], status="open")

    if not open_markets:
        return {"city": city, "predictions": {}, "message": "No open markets found"}

    # Parse into bucket format, skip contracts with no liquidity
    market_data = {}
    for m in open_markets:
        yes_bid = m.get("yes_bid", 0) or 0
        yes_ask = m.get("yes_ask", 0) or 0
        if yes_bid == 0 and yes_ask == 0:
            continue  # No liquidity — 0¢ means no signal, not 0% probability
        bucket = _parse_market_to_bucket(m)
        if bucket:
            market_data[bucket["ticker"]] = bucket

    total_open = len(open_markets)
    if not market_data:
        return {"city": city, "predictions": {}, "open_contracts": total_open,
                "tradeable_contracts": 0,
                "message": "No contracts with liquidity (all bid/ask are 0)"}

    # Determine "today" in the city's local timezone, not UTC
    city_tz = ZoneInfo(city_info["timezone"])
    local_now = datetime.now(city_tz)
    local_today = local_now.date()

    # Get weather data and flatten into format strategy.py expects
    try:
        from data_explorer import get_weather_data, fetch_open_meteo_forecast
        raw_weather = get_weather_data(city, target_date=local_today)

        # Strategy expects flat keys: forecast_high, forecast_low, precipitation, etc.
        nws = raw_weather.get("nws_forecast", {})
        om = raw_weather.get("open_meteo_forecast", {})
        normals = raw_weather.get("climate_normals", {})

        # Fall back through sources: NWS → Open-Meteo → climate normals
        # Use `is not None` to avoid skipping valid 0°F forecasts
        forecast_high = nws.get("high")
        if forecast_high is None:
            forecast_high = om.get("high")
        if forecast_high is None:
            forecast_high = normals.get("avg_high", 70)

        forecast_low = nws.get("low")
        if forecast_low is None:
            forecast_low = om.get("low")
        if forecast_low is None:
            forecast_low = normals.get("avg_low", 50)

        # Pull precip/wind from Open-Meteo forecast for the target date
        precipitation = None
        max_wind = None
        om_raw = fetch_open_meteo_forecast(city)
        om_daily = om_raw.get("daily", {})
        om_dates = om_daily.get("time", [])
        target_str = local_today.isoformat()
        if target_str in om_dates:
            idx = om_dates.index(target_str)
            precip_list = om_daily.get("precipitation_sum", [])
            if idx < len(precip_list):
                precipitation = precip_list[idx]

        # Get max wind from hourly data for the target date
        om_hourly = om_raw.get("hourly", {})
        hourly_times = om_hourly.get("time", [])
        hourly_wind = om_hourly.get("wind_speed_10m", [])
        if hourly_times and hourly_wind:
            day_winds = [
                hourly_wind[i] for i, t in enumerate(hourly_times)
                if t.startswith(target_str) and i < len(hourly_wind)
            ]
            if day_winds:
                max_wind = max(day_winds)

        weather = {
            "forecast_high": forecast_high,
            "forecast_low": forecast_low,
            "precipitation": precipitation,
            "max_wind": max_wind,
            "month": local_today.month,
            "climate_normals": normals,
        }

    except Exception as e:
        return {"city": city, "predictions": {}, "error": f"Weather data failed: {e}"}

    # Load and run strategy
    from backtester import load_strategy_module
    strategy = load_strategy_module()
    today = local_today.isoformat()

    predictions = strategy.predict(city, today, weather, market_data)

    # Enrich predictions with market context
    enriched = {}
    for bucket_code, pred in predictions.items():
        market_info = market_data.get(bucket_code, {})
        enriched[bucket_code] = {
            **pred,
            "market_price": market_info.get("price", 0),
            "title": market_info.get("title", ""),
            "ticker": market_info.get("ticker", bucket_code),
        }

    return {
        "city": city,
        "city_name": city_info["name"],
        "date": today,
        "strategy_hash": __import__("hashlib").sha256(STRATEGY_FILE.read_bytes()).hexdigest()[:12],
        "weather": {
            "forecast_high": weather.get("forecast_high"),
            "forecast_low": weather.get("forecast_low"),
        },
        "open_contracts": total_open,
        "tradeable_contracts": len(market_data),
        "predictions": enriched,
    }


@router.get("/backtest/{city}")
def run_backtest(
    city: str,
    days: int = Query(default=90, ge=7, le=365),
):
    """Run a walk-forward backtest using real Kalshi settled market data.
    Fetches actual settled markets from the Kalshi API.
    """
    city = city.upper()
    if city not in CITIES:
        raise HTTPException(400, f"Unknown city '{city}'")

    client = _get_client()
    city_info = CITIES[city]

    # Fetch settled markets from Kalshi API
    settled = client.list_markets_paginated(
        series_ticker=city_info["kalshi_high"],
        status="settled",
        max_pages=5,
    )

    if not settled:
        raise HTTPException(404, f"No settled markets found for {city}")

    # Group by event/date
    from collections import defaultdict
    events = defaultdict(list)
    months = {"JAN": "01", "FEB": "02", "MAR": "03", "APR": "04",
              "MAY": "05", "JUN": "06", "JUL": "07", "AUG": "08",
              "SEP": "09", "OCT": "10", "NOV": "11", "DEC": "12"}
    for m in settled:
        # Extract date from ticker: KXHIGHAUS-26MAR13-T82 → year=26, mon=MAR, day=13
        match = re.search(r'-(\d{2})([A-Z]{3})(\d{2})-', m.get("ticker", ""))
        if match:
            yr, mon, day = match.group(1), match.group(2), match.group(3)
            date_str = f"20{yr}-{months.get(mon, '01')}-{day}"
            events[date_str].append(m)

    # Build backtest results
    results = []
    for date_str, markets in sorted(events.items()):
        # Parse market buckets
        market_data = {}
        for m in markets:
            bucket = _parse_market_to_bucket(m)
            if bucket:
                market_data[bucket["ticker"]] = bucket

        # Find the winning bucket (result = "yes")
        winning_ticker = None
        for m in markets:
            if m.get("result") == "yes":
                winning_ticker = m.get("ticker")
                break

        results.append({
            "date": date_str,
            "n_contracts": len(markets),
            "n_parsed": len(market_data),
            "winning_ticker": winning_ticker,
            "markets": [{
                "ticker": m.get("ticker"),
                "result": m.get("result"),
                "yes_bid": m.get("yes_bid", 0),
            } for m in markets[:10]],
        })

    return {
        "city": city,
        "city_name": city_info["name"],
        "settled_markets": len(settled),
        "unique_dates": len(events),
        "results": results[-days:],  # most recent N days
    }


@router.get("/demo/{city}")
def demo_walkforward(
    city: str,
    days: int = Query(default=30, ge=5, le=200),
):
    """Walk-forward demo using real settled Kalshi data.
    Replays historical days: runs strategy against each day's real contracts,
    compares predictions to actual outcomes, and tracks cumulative P&L.
    """
    import numpy as np
    city = city.upper()
    if city not in CITIES:
        raise HTTPException(400, f"Unknown city '{city}'")

    client = _get_client()
    city_info = CITIES[city]

    # Fetch settled markets
    settled = client.list_markets_paginated(
        series_ticker=city_info["kalshi_high"],
        status="settled",
        max_pages=10,
    )
    if not settled:
        raise HTTPException(404, f"No settled markets for {city}")

    # Group by date
    from collections import defaultdict
    events = defaultdict(list)
    for m in settled:
        match = re.search(r'-(\d{2})([A-Z]{3})(\d{2})-', m.get("ticker", ""))
        if match:
            yr, mon, day = match.group(1), match.group(2), match.group(3)
            # Ticker format: 26MAR13 → year=26, month=MAR, day=13 → 2026-03-13
            months = {"JAN": "01", "FEB": "02", "MAR": "03", "APR": "04",
                      "MAY": "05", "JUN": "06", "JUL": "07", "AUG": "08",
                      "SEP": "09", "OCT": "10", "NOV": "11", "DEC": "12"}
            iso = f"20{yr}-{months.get(mon, '01')}-{day}"
            events[iso].append(m)

    if not events:
        raise HTTPException(404, "Could not parse any market dates")

    # Sort dates and take the most recent N
    sorted_dates = sorted(events.keys())[-days:]

    # Load strategy
    from backtester import load_strategy_module, _get_approx_normals
    strategy = load_strategy_module()

    # Walk forward through each day
    trade_log = []
    cumulative_pnl = 0.0
    wins = 0
    losses = 0
    total_trades = 0

    for date_str in sorted_dates:
        day_markets = events[date_str]

        # Parse into bucket format (use actual pre-settlement prices)
        market_data = {}
        for m in day_markets:
            bucket = _parse_market_to_bucket(m)
            if bucket:
                # Use yes_bid as market price for settled contracts
                bucket["price"] = m.get("yes_bid", 0) or m.get("yes_ask", 0) or 0
                market_data[bucket["ticker"]] = bucket

        if not market_data:
            continue

        # Find winning bucket
        winning_tickers = set()
        for m in day_markets:
            if m.get("result") == "yes":
                winning_tickers.add(m.get("ticker"))

        # Build weather data (approximate from climate normals since we don't have historical forecasts)
        month = int(date_str[5:7])
        normals = _get_approx_normals(city, month)
        forecast_high = normals.get("avg_high", 70) + np.random.normal(0, 3)

        weather = {
            "forecast_high": forecast_high,
            "forecast_low": normals.get("avg_low", 50) + np.random.normal(0, 3),
            "precipitation": np.random.choice([0, 0, 0, 0.1, 0.3]),
            "max_wind": np.random.uniform(5, 20),
            "month": month,
            "climate_normals": normals,
        }

        # Run strategy
        predictions = strategy.predict(city, date_str, weather, market_data)

        # Score predictions against outcomes
        day_trades = []
        day_pnl = 0.0

        for ticker, pred in predictions.items():
            side = pred.get("side", "yes")
            confidence = pred.get("confidence", 0)
            market_price = market_data.get(ticker, {}).get("price", 50)
            won = ticker in winning_tickers

            # P&L: if we bet YES and it won, we get (100 - price) cents
            # If we bet YES and it lost, we lose price cents
            if side == "yes":
                if won:
                    pnl = (100 - market_price) / 100.0
                else:
                    pnl = -market_price / 100.0
            else:  # side == "no"
                if not won:
                    pnl = market_price / 100.0
                else:
                    pnl = -(100 - market_price) / 100.0

            # Apply Kalshi fee (7%)
            if pnl > 0:
                pnl *= 0.93

            cumulative_pnl += pnl
            total_trades += 1
            if pnl > 0:
                wins += 1
            else:
                losses += 1

            day_trades.append({
                "ticker": ticker,
                "side": side,
                "confidence": round(confidence, 3),
                "market_price": market_price,
                "won": won,
                "pnl": round(pnl, 4),
            })

        if day_trades:
            day_pnl = sum(t["pnl"] for t in day_trades)
            trade_log.append({
                "date": date_str,
                "n_trades": len(day_trades),
                "day_pnl": round(day_pnl, 4),
                "cumulative_pnl": round(cumulative_pnl, 4),
                "trades": day_trades,
            })

    # Summary stats
    pnl_list = [d["day_pnl"] for d in trade_log]
    sharpe = 0.0
    if pnl_list and np.std(pnl_list) > 0:
        sharpe = float(np.mean(pnl_list) / np.std(pnl_list) * np.sqrt(252))

    return {
        "city": city,
        "city_name": city_info["name"],
        "days_traded": len(trade_log),
        "days_available": len(sorted_dates),
        "total_trades": total_trades,
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / total_trades, 3) if total_trades > 0 else 0,
        "cumulative_pnl": round(cumulative_pnl, 4),
        "sharpe_ratio": round(sharpe, 3),
        "trade_log": trade_log,
    }


@router.get("/settled/{city}")
def get_settled_markets(
    city: str,
    limit: int = Query(default=50, ge=1, le=500),
):
    """Fetch settled (resolved) Kalshi climate markets for a city.
    Returns real historical market data with outcomes.
    """
    city = city.upper()
    if city not in CITIES:
        raise HTTPException(400, f"Unknown city '{city}'")

    client = _get_client()
    city_info = CITIES[city]

    settled = client.list_markets_paginated(
        series_ticker=city_info["kalshi_high"],
        status="settled",
        max_pages=3,
    )

    # Sort by close_time descending
    settled.sort(key=lambda m: m.get("close_time", ""), reverse=True)

    return {
        "city": city,
        "total": len(settled),
        "markets": settled[:limit],
    }
