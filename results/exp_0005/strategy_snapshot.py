"""
Extreme Temperature Volatility Expansion Strategy
Kalshi climate markets are EXCLUSIVE RANGE contracts — exactly ONE wins per day.
  "T83" = temp < 83F (bottom bucket, strike_type="less")
  "B87.5" = temp between floor and cap (e.g., 87-88F, strike_type="between")
  "T90" = temp >= 90F (top bucket, strike_type="greater")

Strategy: Calculate dynamic forecast uncertainty based on temperature extremeness.
When forecasts are very hot (>95F) or very cold (<40F), uncertainty increases due to
boundary layer effects and model resolution limits. Use this expanded uncertainty to
compute probability distribution and trade where we diverge from market-implied probabilities.
"""
import re
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    climate_normals = weather_data.get("climate_normals", {})

    if forecast_high is None or not climate_normals:
        return {}

    avg_high = climate_normals.get("avg_high")
    std_high = climate_normals.get("std_high")
    
    if avg_high is None or std_high is None or std_high <= 0:
        return {}

    # Dynamic forecast uncertainty based on temperature extremeness
    # Base uncertainty from market behavior
    base_std = 1.2
    
    # Calculate extremeness factor
    extremeness = abs(forecast_high - avg_high) / std_high
    
    # Expand uncertainty for extreme temperatures
    # std = base_std * (1 + 0.3 * extremeness)
    forecast_std = base_std * (1.0 + 0.3 * extremeness)

    # Parse all buckets and compute our probability for each
    buckets = []
    for code, info in market_data.items():
        if not isinstance(info, dict):
            continue
        price = info.get("price", 50)
        strike = info.get("strike")
        if strike is None:
            m = re.match(r'[BT](\d+\.?\d*)', code)
            if m:
                strike = float(m.group(1))
            else:
                continue

        # Determine bucket type from code and data
        floor_s = info.get("floor_strike", strike)
        cap_s = info.get("cap_strike", strike)

        buckets.append({
            "code": code,
            "price": price,
            "strike": float(strike),
            "floor": float(floor_s) if floor_s is not None else float(strike),
            "cap": float(cap_s) if cap_s is not None else float(strike) + 2,
        })

    if not buckets:
        return {}

    # Sort by strike to identify bottom/top
    buckets.sort(key=lambda b: b["strike"])

    # Compute our probability for each bucket using normal distribution with dynamic uncertainty
    for i, b in enumerate(buckets):
        code = b["code"]
        if i == 0 and code.startswith("T"):
            # Bottom bucket: P(temp < cap)
            z = (b["cap"] - forecast_high) / forecast_std
            b["our_prob"] = _normal_cdf(z)
        elif i == len(buckets) - 1 and code.startswith("T"):
            # Top bucket: P(temp >= floor)
            z = (forecast_high - b["floor"]) / forecast_std
            b["our_prob"] = _normal_cdf(z)
        else:
            # Middle bucket: P(floor <= temp < cap)
            p_below_cap = _normal_cdf((b["cap"] - forecast_high) / forecast_std)
            p_below_floor = _normal_cdf((b["floor"] - forecast_high) / forecast_std)
            b["our_prob"] = max(0.001, p_below_cap - p_below_floor)

    # Normalize our probabilities to sum to 1
    total_prob = sum(b["our_prob"] for b in buckets)
    if total_prob > 0:
        for b in buckets:
            b["our_prob"] /= total_prob

    # Find trades where our expanded-uncertainty probabilities diverge >15% from market
    predictions = {}
    threshold = 0.15  # 15% divergence threshold
    
    for b in buckets:
        market_prob = b["price"] / 100.0
        our_prob = b["our_prob"]
        edge = our_prob - market_prob

        # Skip extreme prices (illiquid)
        if b["price"] <= 2 or b["price"] >= 98:
            continue

        # YES trade: we think it's more likely than market by >15%
        if edge > threshold:
            predictions[b["code"]] = {
                "confidence": min(1.0, edge * 2.0),  # Scale confidence with edge size
                "side": "yes",
            }

        # NO trade: we think it's less likely than market by >15%
        elif -edge > threshold:
            predictions[b["code"]] = {
                "confidence": min(1.0, (-edge) * 2.0),
                "side": "no",
            }

    return predictions


def _normal_cdf(z: float) -> float:
    """Approximate normal CDF."""
    return 1.0 / (1.0 + math.exp(-1.7 * max(-10, min(10, z))))