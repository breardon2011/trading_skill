"""
Urban Heat Island Underpricing Strategy
NWS forecasts often reflect average conditions across forecast zones, but Kalshi settlements
use specific weather stations (often at airports) that may have different microclimates.
Urban heat islands can create systematic 1-3°F warm bias that markets underprice,
especially during high-pressure sunny conditions when UHI effects are strongest.
"""
import re
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    precipitation = weather_data.get("precipitation", 0)
    max_wind = weather_data.get("max_wind", 10)
    climate_normals = weather_data.get("climate_normals", {})

    if forecast_high is None or not climate_normals:
        return {}

    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_std_high = climate_normals.get("std_high", 8.0)

    # Check for Urban Heat Island conditions:
    # 1. Clear/sunny conditions (low precip, low wind)
    # 2. Above normal temperatures
    is_clear = (precipitation is None or precipitation < 0.1) and (max_wind is None or max_wind < 15)
    temp_above_normal = forecast_high > climate_avg_high + 2  # At least 2°F above normal

    # Apply UHI bias when conditions are favorable
    uhi_bias = 0.0
    if is_clear and temp_above_normal:
        # Stronger UHI effect when much warmer than normal
        temp_deviation = forecast_high - climate_avg_high
        if temp_deviation > 10:
            uhi_bias = 2.5  # Strong UHI effect
        elif temp_deviation > 5:
            uhi_bias = 1.8  # Moderate UHI effect
        else:
            uhi_bias = 1.2  # Mild UHI effect

    # Adjust forecast with UHI bias
    adjusted_forecast = forecast_high + uhi_bias

    predictions = {}

    for bucket_code, bucket_info in market_data.items():
        strike = _parse_strike(bucket_code, bucket_info)
        if strike is None:
            continue

        price_cents = bucket_info.get("price", 50) if isinstance(bucket_info, dict) else 50

        # Calculate probability using UHI-adjusted forecast
        # Use climate std as forecast uncertainty
        forecast_std = climate_std_high * 0.6  # Moderate uncertainty

        # P(actual >= strike) using normal CDF
        z = (adjusted_forecast - strike) / forecast_std if forecast_std > 0 else 0
        our_prob = _normal_cdf(z)

        # Market implied probability
        market_prob = price_cents / 100.0

        # Edge calculation
        edge = our_prob - market_prob

        # Trade with lower threshold to ensure activity
        min_edge = 0.06

        if edge > min_edge:
            # Buy YES: UHI-adjusted forecast suggests higher temp
            confidence = min(0.8, edge * 3)
            if confidence > 0.12:
                predictions[bucket_code] = {"confidence": confidence, "side": "yes"}
        elif edge < -min_edge:
            # Buy NO: even with UHI bias, temp likely below strike
            confidence = min(0.8, abs(edge) * 3)
            if confidence > 0.12:
                predictions[bucket_code] = {"confidence": confidence, "side": "no"}

    return predictions


def _parse_strike(bucket_code: str, bucket_info: dict) -> float:
    """Extract strike price from bucket code or info."""
    if isinstance(bucket_info, dict) and "strike" in bucket_info:
        return float(bucket_info["strike"])

    if isinstance(bucket_code, str):
        match = re.match(r'[BT](\d+\.?\d*)', bucket_code)
        if match:
            return float(match.group(1))

    return None


def _normal_cdf(z: float) -> float:
    """Approximate normal CDF using logistic function."""
    return 1.0 / (1.0 + math.exp(-1.7 * max(-10, min(10, z))))