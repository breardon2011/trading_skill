"""
Heat Dome Probability Concentration Strategy
Detect heat dome conditions (no precip, low wind, high temp anomaly) where forecast 
uncertainty is minimized. Calculate concentrated probability mass in single most likely 
bucket using narrow Gaussian. Trade heavily when market misprices this concentration.
"""
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    precipitation = weather_data.get("precipitation")
    max_wind = weather_data.get("max_wind") 
    climate_normals = weather_data.get("climate_normals", {})
    
    if forecast_high is None or not climate_normals:
        return {}
    
    # Get climate statistics
    climate_avg_high = climate_normals.get("avg_high", 70)
    
    # Calculate temperature anomaly
    temp_anomaly = forecast_high - climate_avg_high
    
    # Detect heat dome conditions
    is_heat_dome = (
        (precipitation is None or precipitation == 0) and
        (max_wind is None or max_wind < 5.0) and
        temp_anomaly > 10.0
    )
    
    # Skip trading in high-volatility conditions (not heat dome)
    if not is_heat_dome:
        return {}
    
    # Heat dome detected - use narrow forecast distribution
    # Heat domes create highly concentrated temperature distributions
    forecast_std = 2.0  # Narrow Gaussian for heat dome conditions
    
    # Parse market data to find temperature buckets
    temp_buckets = []
    for bucket_code, bucket_info in market_data.items():
        strike_type = bucket_info.get("strike_type")
        price = bucket_info.get("price", 50)
        
        if strike_type == "less":
            # Bottom bucket: temp < cap_strike
            cap_strike = bucket_info.get("cap_strike")
            if cap_strike is not None:
                temp_buckets.append((bucket_code, float('-inf'), cap_strike, price))
        elif strike_type == "between":
            # Middle bucket: floor_strike <= temp < cap_strike  
            floor_strike = bucket_info.get("floor_strike")
            cap_strike = bucket_info.get("cap_strike")
            if floor_strike is not None and cap_strike is not None:
                temp_buckets.append((bucket_code, floor_strike, cap_strike, price))
        elif strike_type == "greater":
            # Top bucket: temp >= floor_strike
            floor_strike = bucket_info.get("floor_strike")
            if floor_strike is not None:
                temp_buckets.append((bucket_code, floor_strike, float('inf'), price))
    
    if not temp_buckets:
        return {}
    
    # Calculate theoretical probabilities using narrow forecast distribution
    def normal_cdf(x, mean, std):
        return 0.5 * (1 + math.erf((x - mean) / (std * math.sqrt(2))))
    
    def bucket_probability(low_temp, high_temp, forecast_mean, forecast_std):
        if low_temp == float('-inf'):
            return normal_cdf(high_temp, forecast_mean, forecast_std)
        elif high_temp == float('inf'):
            return 1.0 - normal_cdf(low_temp, forecast_mean, forecast_std)
        else:
            return normal_cdf(high_temp, forecast_mean, forecast_std) - normal_cdf(low_temp, forecast_mean, forecast_std)
    
    # Find the single most likely bucket (highest theoretical probability)
    best_bucket = None
    max_prob = 0.0
    
    bucket_probs = []
    for bucket_code, low_temp, high_temp, market_price in temp_buckets:
        theoretical_prob = bucket_probability(low_temp, high_temp, forecast_high, forecast_std)
        bucket_probs.append((bucket_code, theoretical_prob, market_price))
        
        if theoretical_prob > max_prob:
            max_prob = theoretical_prob
            best_bucket = (bucket_code, low_temp, high_temp, market_price, theoretical_prob)
    
    if best_bucket is None:
        return {}
    
    predictions = {}
    
    # Trade heavily on the most likely bucket if market price < fair_value - 10 cents
    bucket_code, low_temp, high_temp, market_price, theoretical_prob = best_bucket
    fair_value = theoretical_prob * 100.0  # Convert to cents
    
    if market_price < fair_value - 10:
        # Market is significantly underpricing the most likely outcome
        price_edge = fair_value - market_price
        confidence = min(1.0, price_edge / 50.0)  # Scale by price edge, cap at 1.0
        
        if confidence > 0.2:  # Minimum threshold for trading
            predictions[bucket_code] = {"confidence": confidence, "side": "yes"}
    
    return predictions