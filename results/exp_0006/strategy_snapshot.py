"""
Model Ensemble Consensus-Divergence Strategy
When NWS forecasts deviate strongly from climate normals, it indicates high model disagreement.
Markets often underestimate this uncertainty, creating trading opportunities on boundary buckets.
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

    # Model disagreement proxy: how far forecast deviates from climate normal
    forecast_deviation = abs(forecast_high - avg_high) / std_high
    
    # Disagreement factor increases with extreme deviations
    # When models disagree, forecast errors are larger
    disagreement_factor = 0.4 * forecast_deviation
    
    # Base market-calibrated uncertainty
    base_std = 1.1
    
    # Enhanced uncertainty during high model disagreement periods
    forecast_std = base_std * (1.0 + disagreement_factor)

    # Parse all buckets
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

    # Sort by strike
    buckets.sort(key=lambda b: b["strike"])

    # Compute probabilities using enhanced uncertainty model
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

    # Normalize probabilities
    total_prob = sum(b["our_prob"] for b in buckets)
    if total_prob > 0:
        for b in buckets:
            b["our_prob"] /= total_prob

    # Focus on boundary buckets where disagreement matters most
    # These are most sensitive to forecast errors
    predictions = {}
    threshold = 0.12  # 12% divergence threshold
    
    for b in buckets:
        market_prob = b["price"] / 100.0
        our_prob = b["our_prob"]
        edge = our_prob - market_prob

        # Skip extreme prices
        if b["price"] <= 3 or b["price"] >= 97:
            continue

        # Enhanced edge detection during high disagreement periods
        # Scale edge requirements by disagreement factor
        effective_threshold = threshold * (1.0 - 0.3 * min(disagreement_factor, 1.0))
        
        # YES trade: market underestimates probability
        if edge > effective_threshold:
            # Higher confidence during high disagreement periods
            base_confidence = edge * 2.5
            disagreement_bonus = 0.2 * disagreement_factor
            predictions[b["code"]] = {
                "confidence": min(1.0, base_confidence + disagreement_bonus),
                "side": "yes",
            }

        # NO trade: market overestimates probability  
        elif -edge > effective_threshold:
            base_confidence = (-edge) * 2.5
            disagreement_bonus = 0.2 * disagreement_factor
            predictions[b["code"]] = {
                "confidence": min(1.0, base_confidence + disagreement_bonus),
                "side": "no",
            }

    return predictions


def _normal_cdf(z: float) -> float:
    """Approximate normal CDF."""
    return 1.0 / (1.0 + math.exp(-1.7 * max(-10, min(10, z))))