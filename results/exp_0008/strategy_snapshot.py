"""
Spring Shoulder Season Regime Detection Strategy
Focus on March-May period when synoptic patterns transition between winter and summer regimes.
Markets underestimate probability of large forecast errors during regime uncertainty.
Target tail buckets when forecasts show extreme departures from climate normals.
"""
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    month = weather_data.get("month")
    climate_normals = weather_data.get("climate_normals", {})
    
    if forecast_high is None or month is None or not climate_normals:
        return {}
    
    # Focus only on spring shoulder season (March-May)
    if month not in [3, 4, 5]:
        return {}
    
    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_std_high = climate_normals.get("std_high", 8.0)
    
    if climate_std_high <= 0:
        return {}
    
    # Calculate forecast deviation from climate normal in standard deviations
    forecast_deviation = (forecast_high - climate_avg_high) / climate_std_high
    
    # Only trade when forecast shows extreme departure (>1.5 std devs)
    if abs(forecast_deviation) < 1.5:
        return {}
    
    # Parse market buckets to identify tail buckets
    tail_buckets = []
    
    for bucket_code, bucket_info in market_data.items():
        strike_type = bucket_info.get("strike_type")
        floor_strike = bucket_info.get("floor_strike")
        cap_strike = bucket_info.get("cap_strike")
        price = bucket_info.get("price", 0)
        
        # Skip if missing critical info
        if strike_type is None or price <= 0:
            continue
        
        # Identify tail buckets (top and bottom)
        is_tail_bucket = False
        tail_direction = None
        
        if strike_type == "less":  # Bottom tail bucket
            is_tail_bucket = True
            tail_direction = "cold"
        elif strike_type == "greater":  # Top tail bucket
            is_tail_bucket = True
            tail_direction = "hot"
        
        if is_tail_bucket:
            tail_buckets.append((bucket_code, tail_direction, price, bucket_info))
    
    if not tail_buckets:
        return {}
    
    predictions = {}
    
    # Spring regime uncertainty factor: higher volatility in transitional months
    spring_volatility_multiplier = {3: 1.4, 4: 1.5, 5: 1.3}  # Peak uncertainty in April
    regime_uncertainty = spring_volatility_multiplier.get(month, 1.0)
    
    # Enhanced forecast error during spring transitions
    # Historical analysis shows 10-15°F forecast errors during blocking patterns
    spring_forecast_error = climate_std_high * regime_uncertainty
    
    for bucket_code, tail_direction, price, bucket_info in tail_buckets:
        # Determine if forecast deviation matches tail direction
        forecast_favors_tail = False
        
        if tail_direction == "hot" and forecast_deviation > 1.5:
            # Hot forecast, hot tail bucket
            forecast_favors_tail = True
        elif tail_direction == "cold" and forecast_deviation < -1.5:
            # Cold forecast, cold tail bucket
            forecast_favors_tail = True
        
        if not forecast_favors_tail:
            continue
        
        # Calculate implied probability from market price
        market_prob = price / 100.0
        
        # Estimate actual tail probability accounting for spring regime uncertainty
        # Larger deviations during spring have higher fat-tail probability
        abs_deviation = abs(forecast_deviation)
        
        # Base tail probability from normal distribution
        base_tail_prob = 2 * (1 - norm_cdf(abs_deviation))  # Two-tailed
        
        # Adjust for spring fat-tail effects
        # Spring blocking patterns can cause forecast errors 2-3x larger than normal
        fat_tail_multiplier = 1.0 + (regime_uncertainty - 1.0) * (abs_deviation / 2.0)
        adjusted_tail_prob = min(0.4, base_tail_prob * fat_tail_multiplier)  # Cap at 40%
        
        # Only trade if market significantly underprices tail risk
        prob_edge = adjusted_tail_prob - market_prob
        
        if prob_edge > 0.05:  # At least 5% edge
            # Confidence scales with edge size and forecast extremity
            edge_factor = min(prob_edge / 0.15, 1.0)  # Normalize to 15% max edge
            extremity_factor = min((abs_deviation - 1.5) / 2.0, 1.0)  # More extreme = higher confidence
            regime_factor = (regime_uncertainty - 1.0) / 0.5  # Peak in April
            
            confidence = edge_factor * extremity_factor * regime_factor * 0.8
            confidence = max(0.2, min(confidence, 0.9))
            
            predictions[bucket_code] = {"confidence": confidence, "side": "yes"}
    
    return predictions


def norm_cdf(x):
    """Approximate normal cumulative distribution function"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))