"""
Market Mispricing During Forecast Regime Changes Strategy
Markets often lag when forecast patterns shift dramatically between days. Large forecast jumps (>10°F) 
indicate synoptic pattern changes that markets under-price due to anchoring bias to recent conditions.
Focus on shoulder seasons when pattern changes are most dramatic.
"""
import re
import math
from typing import Dict

# Global variables to track forecast history
_forecast_history = {}

def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    global _forecast_history
    
    forecast_high = weather_data.get("forecast_high")
    forecast_low = weather_data.get("forecast_low")
    month = weather_data.get("month")
    climate_normals = weather_data.get("climate_normals", {})
    
    if forecast_high is None or forecast_low is None or not climate_normals:
        return {}
    
    # Get climate context
    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_std_high = climate_normals.get("std_high", 8.0)
    
    # Initialize forecast history for this city
    if city not in _forecast_history:
        _forecast_history[city] = []
    
    # Calculate forecast deviation from normal
    forecast_deviation = (forecast_high - climate_avg_high) / climate_std_high if climate_std_high > 0 else 0
    
    # Store current forecast for future regime change detection
    _forecast_history[city].append({
        "date": date,
        "forecast_high": forecast_high,
        "deviation": forecast_deviation
    })
    
    # Keep only last 3 days of history
    if len(_forecast_history[city]) > 3:
        _forecast_history[city] = _forecast_history[city][-3:]
    
    # Need at least 2 days of history to detect regime changes
    if len(_forecast_history[city]) < 2:
        return {}
    
    # Focus on shoulder seasons (March-May, Sept-Nov) when pattern changes are most dramatic
    shoulder_seasons = [3, 4, 5, 9, 10, 11]
    if month not in shoulder_seasons:
        return {}
    
    # Calculate forecast change from previous day
    prev_forecast = _forecast_history[city][-2]["forecast_high"]
    current_forecast = forecast_high
    
    forecast_change = current_forecast - prev_forecast
    
    # Detect regime changes: large forecast jumps (>8°F) normalized by climate volatility
    regime_change_threshold = max(8.0, climate_std_high * 1.0)
    
    if abs(forecast_change) < regime_change_threshold:
        return {}
    
    # Check if this continues a pattern from previous day (if we have 3+ days)
    pattern_continuation = False
    if len(_forecast_history[city]) >= 3:
        prev_change = _forecast_history[city][-2]["forecast_high"] - _forecast_history[city][-3]["forecast_high"]
        # Same direction changes indicate regime continuation
        if (forecast_change > 0 and prev_change > 0) or (forecast_change < 0 and prev_change < 0):
            pattern_continuation = True
    
    # Parse market data to find temperature buckets
    temp_buckets = []
    for bucket_code, data in market_data.items():
        strike_type = data.get("strike_type", "")
        strike = data.get("strike")
        floor_strike = data.get("floor_strike")
        cap_strike = data.get("cap_strike")
        price = data.get("price", 50)
        
        if strike_type == "less" and strike is not None:
            temp_buckets.append((bucket_code, "less", strike, None, price))
        elif strike_type == "greater" and strike is not None:
            temp_buckets.append((bucket_code, "greater", strike, None, price))
        elif strike_type == "between" and floor_strike is not None and cap_strike is not None:
            temp_buckets.append((bucket_code, "between", floor_strike, cap_strike, price))
    
    if not temp_buckets:
        return {}
    
    predictions = {}
    
    # Regime change strategy: bet on extreme buckets when large forecast changes occur
    # Markets often underestimate the persistence of new weather patterns
    
    # Determine regime direction and target buckets
    warming_regime = forecast_change > 0
    
    # Calculate regime change magnitude (normalized by climate volatility)
    change_magnitude = abs(forecast_change) / climate_std_high if climate_std_high > 0 else 1.0
    
    # Base confidence increases with change magnitude and pattern continuation
    base_confidence = min(0.8, 0.3 + change_magnitude * 0.2)
    if pattern_continuation:
        base_confidence *= 1.3  # Boost confidence for pattern continuation
    
    # Target extreme buckets based on regime direction
    for bucket_code, strike_type, strike1, strike2, price in temp_buckets:
        trade_bucket = False
        confidence_modifier = 1.0
        
        if warming_regime:
            # Target high temperature buckets for warming regimes
            if strike_type == "greater":
                # High bucket - more likely with warming regime
                if strike1 <= forecast_high + climate_std_high:
                    trade_bucket = True
                    # Closer strikes get higher confidence
                    distance_factor = max(0.5, 1.0 - abs(strike1 - forecast_high) / (climate_std_high * 2))
                    confidence_modifier = distance_factor
            elif strike_type == "between":
                # Mid-range buckets near forecast
                bucket_center = (strike1 + strike2) / 2
                if bucket_center >= forecast_high - climate_std_high * 0.5:
                    trade_bucket = True
                    distance_factor = max(0.3, 1.0 - abs(bucket_center - forecast_high) / (climate_std_high * 1.5))
                    confidence_modifier = distance_factor * 0.8  # Lower confidence for mid-range
        else:
            # Cooling regime - target low temperature buckets
            if strike_type == "less":
                # Low bucket - more likely with cooling regime
                if strike1 >= forecast_high - climate_std_high:
                    trade_bucket = True
                    distance_factor = max(0.5, 1.0 - abs(strike1 - forecast_high) / (climate_std_high * 2))
                    confidence_modifier = distance_factor
            elif strike_type == "between":
                # Mid-range buckets near forecast
                bucket_center = (strike1 + strike2) / 2
                if bucket_center <= forecast_high + climate_std_high * 0.5:
                    trade_bucket = True
                    distance_factor = max(0.3, 1.0 - abs(bucket_center - forecast_high) / (climate_std_high * 1.5))
                    confidence_modifier = distance_factor * 0.8
        
        if trade_bucket:
            # Market mispricing factor: markets often underestimate regime changes
            # If bucket price is too low given the regime change, bet YES
            expected_prob = 0.6 if confidence_modifier > 0.7 else 0.4
            market_prob = price / 100.0
            
            if market_prob < expected_prob * 0.8:  # Market underpricing threshold
                final_confidence = base_confidence * confidence_modifier
                final_confidence = max(0.2, min(final_confidence, 0.9))
                
                predictions[bucket_code] = {
                    "confidence": final_confidence,
                    "side": "yes"
                }
                
                # Limit to 2 trades max
                if len(predictions) >= 2:
                    break
    
    return predictions