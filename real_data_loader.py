"""
Load real Kalshi climate market data from FinancialFreedom repo.
Uses timestamped trade CSVs for pre-settlement prices (VWAP)
and settled_markets.json for outcomes.
"""

import json
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

FF_DATA = Path("/Users/peter_zirui_wei/FinancialFreedom/data/climate_ladder")
FF_DATA_TMIN = Path("/Users/peter_zirui_wei/FinancialFreedom/data/climate_ladder_tmin")
FF_TRADES = FF_DATA / "trades"
FF_TRADES_TMIN = FF_DATA_TMIN / "trades"

# City code mapping: our config -> FinancialFreedom naming
CITY_MAP_TMAX = {
    "AUS": "Austin", "CHI": "Chicago", "DEN": "Denver",
    "LAX": "LA", "MIA": "Miami", "PHIL": "Philadelphia",
}
CITY_MAP_TMIN = {
    "AUS": "Austin", "CHI": "Chicago", "DEN": "Denver",
    "LAX": "LA", "MIA": "Miami", "NYC": "NYC", "PHIL": "Philadelphia",
}

# Kalshi event ticker prefix -> our city code
EVENT_PREFIX_MAP = {
    "KXHIGHAUS": "AUS", "HIGHAUS": "AUS",
    "KXHIGHCHI": "CHI", "HIGHCHI": "CHI",
    "KXHIGHDEN": "DEN",
    "KXHIGHLAX": "LAX",
    "KXHIGHMIA": "MIA", "HIGHMIA": "MIA",
    "KXHIGHPHIL": "PHIL",
}


def load_settled_markets(market_type: str = "tmax") -> List[Dict]:
    """Load all settled climate markets."""
    if market_type == "tmax":
        path = FF_DATA / "settled_markets.json"
    else:
        path = FF_DATA_TMIN / "settled_markets_tmin.json"

    if not path.exists():
        print(f"[real_data] {path} not found")
        return []

    with open(path) as f:
        data = json.load(f)
    print(f"[real_data] Loaded {len(data)} settled {market_type} markets")
    return data


def load_historical_temps(city: str, market_type: str = "tmax") -> pd.DataFrame:
    """Load historical temperature data for a city."""
    if market_type == "tmax":
        city_name = CITY_MAP_TMAX.get(city)
        if not city_name:
            return pd.DataFrame()
        path = FF_DATA / "historical_tmax" / f"{city_name}_tmax.csv"
        col = "tmax_f"
    else:
        city_name = CITY_MAP_TMIN.get(city)
        if not city_name:
            return pd.DataFrame()
        path = FF_DATA_TMIN / "historical_tmin" / f"{city_name}_tmin.csv"
        col = "tmin_f"

    if not path.exists():
        print(f"[real_data] {path} not found")
        return pd.DataFrame()

    df = pd.read_csv(path, parse_dates=["date"])
    df = df.rename(columns={col: "actual_temp"})
    print(f"[real_data] {city} {market_type}: {len(df)} days ({df['date'].min().date()} to {df['date'].max().date()})")
    return df


def _load_trade_vwap(ticker: str, city: str, market_type: str = "tmax",
                     hours_before: int = 12) -> Optional[float]:
    """
    Compute VWAP from trade CSV for a given market ticker.
    Uses trades from 4-24 hours before settlement (excludes last-minute trades
    where outcome is already obvious).
    Returns VWAP in cents, or None if no trade data.
    """
    if market_type == "tmax":
        city_name = CITY_MAP_TMAX.get(city)
        trades_dir = FF_TRADES
    else:
        city_name = CITY_MAP_TMIN.get(city)
        trades_dir = FF_TRADES_TMIN

    if not city_name:
        return None

    csv_path = trades_dir / city_name / f"{ticker}.csv"
    if not csv_path.exists():
        return None

    try:
        df = pd.read_csv(csv_path)
        if df.empty or 'yes_price' not in df.columns:
            return None

        if 'created_time' in df.columns and len(df) > 1:
            df['created_time'] = pd.to_datetime(df['created_time'], utc=True)
            # Sort chronologically
            df = df.sort_values('created_time')
            latest = df['created_time'].max()
            # Use trades from 8h+ before settlement (avoid near-settlement informed trades)
            cutoff = latest - timedelta(hours=8)
            early_trades = df[df['created_time'] < cutoff]
            if len(early_trades) >= 2:
                df = early_trades

        # VWAP = sum(price * volume) / sum(volume)
        total_vol = df['count'].sum()
        if total_vol == 0:
            return float(df['yes_price'].median())
        vwap = (df['yes_price'] * df['count']).sum() / total_vol
        return round(float(vwap), 1)
    except Exception:
        return None


# Cache for trade VWAPs to avoid re-reading CSVs
_vwap_cache: Dict[str, Optional[float]] = {}


def _get_cached_vwap(ticker: str, city: str, market_type: str = "tmax") -> Optional[float]:
    key = f"{ticker}:{city}:{market_type}"
    if key not in _vwap_cache:
        _vwap_cache[key] = _load_trade_vwap(ticker, city, market_type)
    return _vwap_cache[key]


def build_backtest_dataset(city: str, market_type: str = "tmax") -> List[Dict]:
    """
    Build a backtest dataset combining real market data + actual temperatures.

    Returns list of daily records:
    {
        date: str,
        actual_temp: float,       # Settlement temperature
        markets: {                # Real market prices at settlement
            "B87.5": {strike: 87.5, last_price: 45, result: "yes", volume: 1234},
            ...
        },
        event_ticker: str,
    }
    """
    # Load settled markets
    all_markets = load_settled_markets(market_type)

    # Filter for this city
    city_markets = []
    for m in all_markets:
        event = m.get("event_ticker", "")
        prefix = event.split("-")[0] if "-" in event else event
        mapped_city = EVENT_PREFIX_MAP.get(prefix)
        if mapped_city == city:
            city_markets.append(m)

    if not city_markets:
        print(f"[real_data] No settled markets for {city}")
        return []

    # Group by event (= day)
    events = {}
    for m in city_markets:
        event = m["event_ticker"]
        if event not in events:
            events[event] = []
        events[event].append(m)

    # Load historical temps
    temps = load_historical_temps(city, market_type)
    temp_by_date = {}
    if not temps.empty:
        for _, row in temps.iterrows():
            temp_by_date[row["date"].strftime("%Y-%m-%d")] = row["actual_temp"]

    # Build dataset
    dataset = []
    for event_ticker, markets in sorted(events.items()):
        # Parse date from event ticker: KXHIGHAUS-26MAR05 -> 2026-03-05
        parts = event_ticker.split("-")
        if len(parts) < 2:
            continue
        date_str = _parse_event_date(parts[1])
        if not date_str:
            continue

        # Get actual temperature from expiration_value or historical data
        exp_val = markets[0].get("expiration_value")
        actual_temp = float(exp_val) if exp_val else temp_by_date.get(date_str)
        if actual_temp is None:
            continue

        # Build market price dict
        market_prices = {}
        for m in markets:
            ticker = m.get("ticker", "")
            # Extract bucket label from ticker: KXHIGHAUS-26MAR05-B87.5
            bucket_parts = ticker.split("-")
            if len(bucket_parts) >= 3:
                bucket_code = bucket_parts[-1]  # e.g., "B87.5" or "T90"
            else:
                continue

            strike = m.get("floor_strike")
            if strike is None:
                # Parse from bucket code
                if bucket_code.startswith("B"):
                    try:
                        strike = float(bucket_code[1:])
                    except ValueError:
                        continue
                elif bucket_code.startswith("T"):
                    try:
                        strike = float(bucket_code[1:])
                    except ValueError:
                        continue
                else:
                    continue

            # Use pre-settlement VWAP from trade data if available
            vwap = _get_cached_vwap(ticker, city, market_type)
            raw_price = m.get("last_price", 50)
            # Use VWAP if available, otherwise fall back to last_price
            price = int(vwap) if vwap is not None else raw_price
            # Clamp to valid range
            price = max(1, min(99, price))

            market_prices[bucket_code] = {
                "strike": float(strike),
                "floor_strike": m.get("floor_strike"),
                "cap_strike": m.get("cap_strike"),
                "strike_type": m.get("strike_type", "between"),
                "last_price": raw_price,
                "price": price,
                "vwap": vwap,
                "result": m.get("result", ""),
                "volume": m.get("volume", 0),
                "yes_bid": m.get("yes_bid", 0),
                "yes_ask": m.get("yes_ask", 0),
                "ticker": ticker,
            }

        if not market_prices:
            continue

        dataset.append({
            "date": date_str,
            "actual_temp": actual_temp,
            "actual_high": actual_temp if market_type == "tmax" else None,
            "actual_low": actual_temp if market_type == "tmin" else None,
            "markets": market_prices,
            "event_ticker": event_ticker,
            "city": city,
            "market_type": market_type,
        })

    dataset.sort(key=lambda x: x["date"])
    print(f"[real_data] {city} {market_type}: {len(dataset)} trading days with market data")
    return dataset


def _parse_event_date(date_code: str) -> Optional[str]:
    """Parse date from Kalshi event code like '26MAR05' -> '2026-03-05'."""
    import re
    months = {
        "JAN": "01", "FEB": "02", "MAR": "03", "APR": "04",
        "MAY": "05", "JUN": "06", "JUL": "07", "AUG": "08",
        "SEP": "09", "OCT": "10", "NOV": "11", "DEC": "12",
    }
    match = re.match(r"(\d{2})([A-Z]{3})(\d{2})", date_code)
    if not match:
        return None
    year = f"20{match.group(1)}"
    month = months.get(match.group(2))
    day = match.group(3)
    if not month:
        return None
    return f"{year}-{month}-{day}"


def get_available_cities() -> Dict[str, List[str]]:
    """Return available cities for each market type."""
    tmax_cities = []
    for code in CITY_MAP_TMAX:
        df = load_historical_temps(code, "tmax")
        if not df.empty:
            tmax_cities.append(code)

    tmin_cities = []
    for code in CITY_MAP_TMIN:
        df = load_historical_temps(code, "tmin")
        if not df.empty:
            tmin_cities.append(code)

    return {"tmax": tmax_cities, "tmin": tmin_cities}


if __name__ == "__main__":
    print("=== Real Data Loader Test ===\n")

    # Test Austin tmax
    dataset = build_backtest_dataset("AUS", "tmax")
    if dataset:
        d = dataset[0]
        print(f"\nFirst day: {d['date']}, actual={d['actual_temp']}F")
        print(f"  Markets: {len(d['markets'])} buckets")
        for k, v in sorted(d["markets"].items()):
            print(f"    {k}: strike={v['strike']} price={v['last_price']}c result={v['result']} vol={v['volume']}")

    # Test Chicago
    dataset_chi = build_backtest_dataset("CHI", "tmax")
    if dataset_chi:
        print(f"\nChicago: {len(dataset_chi)} days")
