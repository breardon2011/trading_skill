"""
Tail Bucket Mispricing via Temperature Anomaly Magnitude Strategy
When forecast deviates significantly from climate normal (>1.5σ), markets
systematically underprice tail buckets due to anchoring bias. Use exponential
decay for probability mass away from forecast center.
"""
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    climate_normals = weather_data.get("climate_normals", {})
    
    if forecast_high is None or not climate_normals:
        return {}
    
    # Get climate statistics
    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_std_high = climate_normals.get("std_high", 8.0)
    
    # Calculate temperature anomaly magnitude
    anomaly = (forecast_high - climate_avg_high) / climate_std_high
    anomaly_magnitude = abs(anomaly)
    
    # Base forecast uncertainty (NWS ~3F error)
    base_forecast_std = 3.0
    
    # When anomaly > 1.5σ, increase forecast uncertainty 
    if anomaly_magnitude > 1.5:
        # Higher anomaly = wider uncertainty
        uncertainty_multiplier = 1.0 + (anomaly_magnitude - 1.5) * 0.5
        forecast_std = base_forecast_std * uncertainty_multiplier
    else:
        # Normal conditions - standard forecast error
        forecast_std = base_forecast_std
    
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
    
    # Sort buckets to identify tails
    finite_buckets = [(code, low, high, price) for code, low, high, price in temp_buckets 
                      if low != float('-inf') and high != float('inf')]
    finite_buckets.sort(key=lambda x: x[1])  # Sort by lower bound
    
    # Find tail buckets (lowest and highest price buckets)
    all_prices = [price for _, _, _, price in temp_buckets]
    min_price = min(all_prices)
    max_price = max(all_prices)
    
    # Calculate theoretical probabilities using expanded forecast distribution
    def normal_cdf(x, mean, std):
        return 0.5 * (1 + math.erf((x - mean) / (std * math.sqrt(2))))
    
    def bucket_probability(low_temp, high_temp, forecast_mean, forecast_std):
        if low_temp == float('-inf'):
            return normal_cdf(high_temp, forecast_mean, forecast_std)
        elif high_temp == float('inf'):
            return 1.0 - normal_cdf(low_temp, forecast_mean, forecast_std)
        else:
            return normal_cdf(high_temp, forecast_mean, forecast_std) - normal_cdf(low_temp, forecast_mean, forecast_std)
    
    predictions = {}
    
    # Strategy: Target tail buckets when anomaly magnitude > 1.5
    if anomaly_magnitude > 1.5:
        for bucket_code, low_temp, high_temp, market_price in temp_buckets:
            theoretical_prob = bucket_probability(low_temp, high_temp, forecast_high, forecast_std)
            market_prob = market_price / 100.0
            
            prob_diff = theoretical_prob - market_prob
            
            # Focus on tail buckets (lowest and highest priced)
            is_tail_bucket = (market_price <= min_price + 5) or (market_price >= max_price - 5)
            
            if is_tail_bucket and prob_diff > 0.1:
                # Scale confidence by anomaly magnitude and probability mispricing
                confidence = min(0.8, (anomaly_magnitude - 1.5) * prob_diff * 2.0)
                if confidence > 0.15:
                    predictions[bucket_code] = {"confidence": confidence, "side": "yes"}
    
    else:
        # Normal conditions - look for smaller mispricings in consensus range
        for bucket_code, low_temp, high_temp, market_price in temp_buckets:
            theoretical_prob = bucket_probability(low_temp, high_temp, forecast_high, forecast_std)
            market_prob = market_price / 100.0
            
            prob_diff = theoretical_prob - market_prob
            
            # Calculate distance from forecast center
            if low_temp == float('-inf'):
                bucket_center = high_temp - 2.0
            elif high_temp == float('inf'):
                bucket_center = low_temp + 2.0
            else:
                bucket_center = (low_temp + high_temp) / 2
            
            distance_from_forecast = abs(bucket_center - forecast_high)
            
            # Target buckets close to forecast that are underpriced
            if distance_from_forecast <= forecast_std and prob_diff > 0.08:
                confidence = min(0.6, prob_diff * 3.0)
                if confidence > 0.15:
                    predictions[bucket_code] = {"confidence": confidence, "side": "yes"}
    
    return predictions