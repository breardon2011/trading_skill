"""
Kalshi Climate Market Client.
Adapted from KalshiResearch/scripts/kalshi_api.py + kalshi_auth.py.
Adds climate-specific helpers for KXHIGHT*/KXLOWT* markets.
"""

import os
import re
import time
import base64
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlencode

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env", override=True)

from config import KALSHI_BASE_URL, CITIES, DATA_CACHE_DIR, CACHE_TTL_MARKET


# =============================================================================
# AUTH (inlined from kalshi_auth.py)
# =============================================================================

def _load_private_key(private_key_pem: str):
    from cryptography.hazmat.primitives import serialization
    private_key_pem = private_key_pem.strip()
    if (private_key_pem.startswith('"') and private_key_pem.endswith('"')) or (
        private_key_pem.startswith("'") and private_key_pem.endswith("'")
    ):
        private_key_pem = private_key_pem[1:-1]
    private_key_pem = private_key_pem.replace("\\n", "\n").strip()
    return serialization.load_pem_private_key(
        private_key_pem.encode("utf-8"), password=None
    )


def build_auth_headers(
    method: str, endpoint: str,
    key_id: Optional[str] = None, private_key_pem: Optional[str] = None,
    bearer_token: Optional[str] = None,
) -> Dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if key_id and private_key_pem:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import padding
        timestamp = str(int(time.time() * 1000))
        path = f"/trade-api/v2/{endpoint.lstrip('/')}"
        message = f"{timestamp}{method.upper()}{path}"
        private_key = _load_private_key(private_key_pem)
        signature = private_key.sign(
            message.encode("utf-8"),
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH),
            hashes.SHA256(),
        )
        headers.update({
            "KALSHI-ACCESS-KEY": key_id,
            "KALSHI-ACCESS-TIMESTAMP": timestamp,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode("utf-8"),
        })
        return headers
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"
    return headers


def load_auth_from_env() -> Dict[str, Optional[str]]:
    key_id = os.getenv("KALSHI_API_KEY_ID")
    private_key = os.getenv("KALSHI_API_PRIVATE")
    if private_key:
        private_key = private_key.strip()
        if private_key.startswith("file:"):
            key_path = private_key.replace("file:", "", 1).strip()
            if os.path.exists(key_path):
                with open(key_path) as f:
                    private_key = f.read()
            else:
                private_key = None
        elif os.path.exists(private_key):
            with open(private_key) as f:
                private_key = f.read()
        if private_key and "PRIVATE KEY" not in private_key:
            private_key = None
    bearer_token = os.getenv("kalshi") or os.getenv("KALSHI_API_KEY")
    return {"key_id": key_id, "private_key": private_key, "bearer_token": bearer_token}


# =============================================================================
# RATE LIMITER
# =============================================================================

class RateLimiter:
    def __init__(self, min_interval: float = 0.35, max_backoff: float = 30.0):
        self.min_interval = min_interval
        self.max_backoff = max_backoff
        self.last_call = 0.0
        self.failure_count = 0

    def wait(self):
        now = time.time()
        backoff = min(self.min_interval * (2 ** min(self.failure_count, 5)), self.max_backoff)
        elapsed = now - self.last_call
        if elapsed < backoff:
            time.sleep(backoff - elapsed)
        self.last_call = time.time()

    def record_success(self):
        self.failure_count = 0

    def record_failure(self):
        self.failure_count += 1


# =============================================================================
# CLIENT
# =============================================================================

class KalshiClimateClient:
    """Kalshi API client with climate-specific helpers."""

    def __init__(self):
        auth = load_auth_from_env()
        self.key_id = auth.get("key_id")
        self.private_key = auth.get("private_key")
        self.bearer_token = auth.get("bearer_token")
        self.rate_limiter = RateLimiter()
        self._session = requests.Session()
        from requests.adapters import HTTPAdapter
        self._session.mount("https://", HTTPAdapter(pool_connections=10, pool_maxsize=10))

        # Relay proxy support
        self.relay_urls = []
        for var in ("RELAY_URL", "RELAY_URL_BACKUP"):
            val = os.getenv(var, "").strip()
            if val and val not in self.relay_urls:
                self.relay_urls.append(val)

        has_auth = bool((self.key_id and self.private_key) or self.bearer_token)
        print(f"[KalshiClimateClient] Auth: {'OK' if has_auth else 'MISSING'}")

    def _build_headers(self, method: str, endpoint: str) -> Dict[str, str]:
        return build_auth_headers(method, endpoint, self.key_id, self.private_key, self.bearer_token)

    def _get(self, endpoint: str, params: Optional[Dict] = None, timeout: int = 15) -> Optional[Dict]:
        self.rate_limiter.wait()
        headers = self._build_headers("GET", endpoint)
        target = f"{KALSHI_BASE_URL}/{endpoint.lstrip('/')}"
        if params:
            target += f"?{urlencode(params)}"

        for relay_url in self.relay_urls:
            try:
                url = f"{relay_url.rstrip('/')}/?target={quote(target, safe='')}"
                resp = self._session.get(url, headers=headers, timeout=timeout)
                if resp.status_code == 429 or resp.status_code >= 500:
                    continue
                self.rate_limiter.record_success()
                return resp.json() if resp.status_code == 200 else None
            except Exception:
                continue

        try:
            resp = self._session.get(target, headers=headers, timeout=timeout)
            if resp.status_code == 200:
                self.rate_limiter.record_success()
                return resp.json()
            self.rate_limiter.record_failure()
            return None
        except Exception as e:
            self.rate_limiter.record_failure()
            print(f"[KalshiClimateClient] GET {endpoint} failed: {e}")
            return None

    def _post(self, endpoint: str, payload: Dict, timeout: int = 15) -> Optional[Dict]:
        self.rate_limiter.wait()
        headers = self._build_headers("POST", endpoint)
        target = f"{KALSHI_BASE_URL}/{endpoint.lstrip('/')}"
        for relay_url in self.relay_urls:
            try:
                url = f"{relay_url.rstrip('/')}/?target={quote(target, safe='')}"
                resp = self._session.post(url, headers=headers, json=payload, timeout=timeout)
                if resp.status_code in (200, 201):
                    self.rate_limiter.record_success()
                    return resp.json()
                if resp.status_code == 429 or resp.status_code >= 500:
                    continue
            except Exception:
                continue
        try:
            resp = self._session.post(target, headers=headers, json=payload, timeout=timeout)
            if resp.status_code in (200, 201):
                self.rate_limiter.record_success()
                return resp.json()
            self.rate_limiter.record_failure()
            print(f"[KalshiClimateClient] POST {endpoint} failed: {resp.status_code} {resp.text[:200]}")
            return None
        except Exception as e:
            self.rate_limiter.record_failure()
            return None

    # =========================================================================
    # GENERIC MARKET METHODS
    # =========================================================================

    def list_markets(self, series_ticker: Optional[str] = None, event_ticker: Optional[str] = None,
                     status: Optional[str] = "open", limit: int = 200, cursor: Optional[str] = None) -> List[Dict]:
        params = {"limit": limit}
        if series_ticker:
            params["series_ticker"] = series_ticker
        if event_ticker:
            params["event_ticker"] = event_ticker
        if status:
            params["status"] = status
        if cursor:
            params["cursor"] = cursor
        data = self._get("markets", params)
        return data.get("markets", []) if data else []

    def list_markets_paginated(self, series_ticker: Optional[str] = None,
                                event_ticker: Optional[str] = None,
                                status: Optional[str] = "open", max_pages: int = 20) -> List[Dict]:
        all_markets = []
        cursor = None
        for _ in range(max_pages):
            params = {"limit": 200}
            if series_ticker:
                params["series_ticker"] = series_ticker
            if event_ticker:
                params["event_ticker"] = event_ticker
            if status:
                params["status"] = status
            if cursor:
                params["cursor"] = cursor
            data = self._get("markets", params)
            if not data:
                break
            markets = data.get("markets", [])
            if not markets:
                break
            all_markets.extend(markets)
            cursor = data.get("cursor")
            if len(markets) < 200 or not cursor:
                break
        return all_markets

    def get_market(self, ticker: str) -> Optional[Dict]:
        data = self._get(f"markets/{ticker}")
        return data.get("market", data) if data else None

    def get_trades(self, ticker: Optional[str] = None, limit: int = 1000,
                   cursor: Optional[str] = None, min_ts: Optional[int] = None,
                   max_ts: Optional[int] = None) -> List[Dict]:
        params = {"limit": min(limit, 1000)}
        if ticker:
            params["ticker"] = ticker
        if cursor:
            params["cursor"] = cursor
        if min_ts:
            params["min_ts"] = min_ts
        if max_ts:
            params["max_ts"] = max_ts
        data = self._get("markets/trades", params)
        return data.get("trades", []) if data else []

    def get_all_trades(self, ticker: str, max_pages: int = 50,
                       min_ts: Optional[int] = None, max_ts: Optional[int] = None) -> List[Dict]:
        all_trades = []
        cursor = None
        for _ in range(max_pages):
            params = {"ticker": ticker, "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            if min_ts:
                params["min_ts"] = min_ts
            if max_ts:
                params["max_ts"] = max_ts
            data = self._get("markets/trades", params)
            if not data:
                break
            trades = data.get("trades", [])
            if not trades:
                break
            all_trades.extend(trades)
            cursor = data.get("cursor")
            if len(trades) < 1000 or not cursor:
                break
        return all_trades

    def get_orderbook(self, ticker: str, depth: int = 10) -> Optional[Dict]:
        data = self._get(f"markets/{ticker}/orderbook", params={"depth": depth})
        return data.get("orderbook", data) if data else None

    def get_balance(self) -> Optional[Dict]:
        return self._get("portfolio/balance")

    def get_positions(self) -> List[Dict]:
        data = self._get("portfolio/positions")
        return data.get("market_positions", []) if data else []

    def create_order(self, ticker: str, action: str, count: int, side: str = "yes",
                     type: str = "market", yes_price: Optional[int] = None) -> Optional[Dict]:
        payload = {"ticker": ticker, "action": action.lower(), "side": side.lower(),
                    "count": int(count), "type": type.lower()}
        if yes_price is not None:
            if not (1 <= yes_price <= 99):
                print(f"[KalshiClimateClient] Invalid price {yes_price}c")
                return None
            payload["yes_price"] = int(yes_price)
        return self._post("portfolio/orders", payload)

    def list_events(self, status: str = "open", series_ticker: Optional[str] = None,
                    limit: int = 200, cursor: Optional[str] = None) -> List[Dict]:
        params = {"limit": limit}
        if status:
            params["status"] = status
        if series_ticker:
            params["series_ticker"] = series_ticker
        if cursor:
            params["cursor"] = cursor
        data = self._get("events", params)
        return data.get("events", []) if data else []

    # =========================================================================
    # CLIMATE-SPECIFIC HELPERS
    # =========================================================================

    def list_climate_markets(self, status: str = "open") -> List[Dict]:
        """List all KXHIGHT*/KXLOWT* climate markets."""
        climate_markets = []
        for city_code, city_info in CITIES.items():
            for prefix in [city_info["kalshi_high"], city_info["kalshi_low"]]:
                markets = self.list_markets_paginated(series_ticker=prefix, status=status)
                for m in markets:
                    m["_city_code"] = city_code
                    m["_type"] = "high" if "HIGH" in prefix else "low"
                climate_markets.extend(markets)
        return climate_markets

    def get_climate_trades(self, city: str, date_range: Optional[tuple] = None,
                           market_type: str = "high") -> List[Dict]:
        """Fetch historical trades for a city's climate markets."""
        city_info = CITIES.get(city)
        if not city_info:
            return []
        prefix = city_info["kalshi_high"] if market_type == "high" else city_info["kalshi_low"]
        markets = self.list_markets_paginated(series_ticker=prefix, status=None, max_pages=5)
        all_trades = []
        min_ts = int(date_range[0].timestamp()) if date_range and date_range[0] else None
        max_ts = int(date_range[1].timestamp()) if date_range and len(date_range) > 1 and date_range[1] else None
        for m in markets[:20]:  # limit to avoid rate limits
            trades = self.get_all_trades(m["ticker"], max_pages=5, min_ts=min_ts, max_ts=max_ts)
            for t in trades:
                t["_city"] = city
                t["_market_ticker"] = m["ticker"]
            all_trades.extend(trades)
        return all_trades

    def get_current_climate_prices(self, city: str) -> Dict[str, Dict]:
        """Get live orderbook for today's climate contracts for a city."""
        city_info = CITIES.get(city)
        if not city_info:
            return {}
        prices = {}
        for mtype, prefix in [("high", city_info["kalshi_high"]), ("low", city_info["kalshi_low"])]:
            markets = self.list_markets(series_ticker=prefix, status="open", limit=50)
            for m in markets:
                ticker = m.get("ticker", "")
                ob = self.get_orderbook(ticker)
                prices[ticker] = {
                    "type": mtype,
                    "title": m.get("title", ""),
                    "yes_bid": m.get("yes_bid", 0),
                    "yes_ask": m.get("yes_ask", 0),
                    "volume": m.get("volume", 0),
                    "orderbook": ob,
                }
        return prices

    @staticmethod
    def implied_temperature(contracts: List[Dict]) -> Dict[str, float]:
        """
        Convert contract prices to implied temperature distribution.
        Each contract is a temperature bucket (e.g., "75-79F").
        Price in cents = implied probability * 100.

        Returns dict with:
        - bucket_probs: {bucket_label: probability}
        - expected_temp: weighted average temperature
        - uncertainty: std dev of implied distribution
        """
        import numpy as np

        bucket_probs = {}
        temps = []
        probs = []

        for c in contracts:
            title = c.get("title", "")
            # Extract temperature range from title like "NYC High Temp 75-79"
            match = re.search(r'(\d+)\s*[-–]\s*(\d+)', title)
            if not match:
                # Try single threshold like "80 or above"
                match = re.search(r'(\d+)\s+or\s+(above|below)', title)
                if match:
                    temp = float(match.group(1))
                    direction = match.group(2)
                    if direction == "above":
                        midpoint = temp + 5
                    else:
                        midpoint = temp - 5
                else:
                    continue
            else:
                low, high = float(match.group(1)), float(match.group(2))
                midpoint = (low + high) / 2

            # Price in cents = probability * 100
            price = c.get("yes_bid", 0) or c.get("yes_ask", 0) or 0
            prob = price / 100.0

            bucket_label = title
            bucket_probs[bucket_label] = prob
            temps.append(midpoint)
            probs.append(prob)

        if not temps:
            return {"bucket_probs": {}, "expected_temp": 0, "uncertainty": 0}

        temps = np.array(temps)
        probs = np.array(probs)

        # Normalize probabilities
        total = probs.sum()
        if total > 0:
            probs = probs / total

        expected = float(np.sum(temps * probs))
        variance = float(np.sum(probs * (temps - expected) ** 2))
        uncertainty = float(np.sqrt(variance))

        return {
            "bucket_probs": bucket_probs,
            "expected_temp": round(expected, 1),
            "uncertainty": round(uncertainty, 1),
        }


if __name__ == "__main__":
    client = KalshiClimateClient()
    print("\nFetching climate markets...")
    markets = client.list_climate_markets()
    print(f"Found {len(markets)} climate markets")
    for m in markets[:10]:
        print(f"  {m.get('ticker', '?'):45s}  bid={m.get('yes_bid', 0):3d}  ask={m.get('yes_ask', 0):3d}")
