"""
Forecast Error Volatility Signal Strategy
Use precipitation and wind as proxies for atmospheric instability, which correlates 
with forecast error variance. When volatility is high, widen forecast distribution 
and look for mispriced tail buckets. When volatility is low, concentrate probability 
mass and fade wide market spreads.
"""
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    precipitation = weather_data.get("precipitation")
    max_wind = weather_data.get("max_wind") 
    month = weather_data.get("month", 6)
    climate_normals = weather_data.get("climate_normals", {})
    
    if forecast_high is None or not climate_normals:
        return {}
    
    # Calculate forecast volatility score from atmospheric instability proxies
    volatility_score = 0.0
    
    # Precipitation component (0-0.4 scale)
    if precipitation is not None and precipitation > 0:
        # Higher precip = higher forecast uncertainty
        precip_factor = min(0.4, precipitation * 0.1)  # Cap at 0.4
        volatility_score += precip_factor
    
    # Wind component (0-0.4 scale)  
    if max_wind is not None and max_wind > 0:
        # Higher wind = more atmospheric mixing/instability
        wind_factor = min(0.4, max_wind * 0.02)  # Cap at 0.4 (20mph+)
        volatility_score += wind_factor
    
    # Seasonal transition component (0-0.4 scale)
    # Higher uncertainty during shoulder seasons (spring/fall)
    seasonal_months = [3, 4, 5, 9, 10, 11]  # Mar-May, Sep-Nov
    if month in seasonal_months:
        volatility_score += 0.3
    elif month in [12, 1, 2, 6, 7, 8]:  # Stable seasons
        volatility_score += 0.1
    
    # Normalize volatility score to 0-1
    volatility_score = min(1.0, volatility_score)
    
    # Get climate statistics
    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_std_high = climate_normals.get("std_high", 8.0)
    
    # Calculate forecast error standard deviation based on volatility
    base_forecast_error = 3.0  # Base NWS forecast error (~3F)
    if volatility_score > 0.6:  # High volatility
        forecast_std = base_forecast_error * (1.0 + volatility_score * 0.8)  # Up to 80% increase
    else:  # Low volatility  
        forecast_std = base_forecast_error * (0.7 + volatility_score * 0.3)  # 70-100% of base
    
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
    
    predictions = {}
    
    # Calculate theoretical probabilities using forecast distribution
    def normal_cdf(x, mean, std):
        return 0.5 * (1 + math.erf((x - mean) / (std * math.sqrt(2))))
    
    def bucket_probability(low_temp, high_temp, forecast_mean, forecast_std):
        if low_temp == float('-inf'):
            return normal_cdf(high_temp, forecast_mean, forecast_std)
        elif high_temp == float('inf'):
            return 1.0 - normal_cdf(low_temp, forecast_mean, forecast_std)
        else:
            return normal_cdf(high_temp, forecast_mean, forecast_std) - normal_cdf(low_temp, forecast_mean, forecast_std)
    
    # Strategy logic based on volatility regime
    for bucket_code, low_temp, high_temp, market_price in temp_buckets:
        theoretical_prob = bucket_probability(low_temp, high_temp, forecast_high, forecast_std)
        market_prob = market_price / 100.0
        
        prob_diff = theoretical_prob - market_prob
        
        if volatility_score > 0.6:  # High volatility regime
            # Look for mispriced tail buckets (market underpricing extreme outcomes)
            bucket_center = (low_temp + high_temp) / 2 if high_temp != float('inf') and low_temp != float('-inf') else forecast_high
            distance_from_forecast = abs(bucket_center - forecast_high) if high_temp != float('inf') and low_temp != float('-inf') else 0
            
            # Focus on tail buckets (>1.5 stdev from forecast) that are underpriced
            if distance_from_forecast > 1.5 * forecast_std and prob_diff > 0.15:
                confidence = min(0.8, volatility_score * prob_diff * 3.0)
                if confidence > 0.2:
                    predictions[bucket_code] = {"confidence": confidence, "side": "yes"}
            
        else:  # Low volatility regime  
            # Concentrate probability mass - fade wide spreads, bet on consensus
            distance_from_forecast = abs(forecast_high - (low_temp + high_temp) / 2) if high_temp != float('inf') and low_temp != float('-inf') else 0
            
            # Look for consensus buckets (close to forecast) that are underpriced
            if distance_from_forecast < forecast_std and prob_diff > 0.1:
                confidence = min(0.7, (1.0 - volatility_score) * prob_diff * 4.0)  
                if confidence > 0.2:
                    predictions[bucket_code] = {"confidence": confidence, "side": "yes"}
            
            # Also fade overpriced distant buckets  
            elif distance_from_forecast > 2.0 * forecast_std and prob_diff < -0.1:
                confidence = min(0.6, (1.0 - volatility_score) * abs(prob_diff) * 2.0)
                if confidence > 0.2:
                    predictions[bucket_code] = {"confidence": confidence, "side": "no"}
    
    return predictions