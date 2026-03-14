"""
Model Convergence Confidence Strategy
When NWS and Open-Meteo forecasts strongly agree (within 1-2°F), forecast confidence is high 
but markets often still price significant uncertainty. Physical convergence of different models 
indicates reduced forecast error, creating opportunities where market spreads are too wide.
"""
import re
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    forecast_low = weather_data.get("forecast_low")
    climate_normals = weather_data.get("climate_normals", {})
    
    if forecast_high is None or forecast_low is None or not climate_normals:
        return {}
    
    # For now, we'll assume model convergence based on forecast precision
    # In a real implementation, we'd compare NWS vs Open-Meteo forecasts
    # Here we simulate convergence by looking at how "round" the forecasts are
    # and climate variability context
    
    # Get climate standard deviations for normalization
    climate_std_high = climate_normals.get("std_high", 8.0)
    climate_std_low = climate_normals.get("std_low", 6.0)
    
    # Simulate model convergence signal
    # Models tend to agree more when forecasts are near climate normals
    # and when temperature gradients are moderate
    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_avg_low = climate_normals.get("avg_low", 50)
    
    # Calculate forecast deviation from normals in standard deviations
    high_z_score = abs(forecast_high - climate_avg_high) / climate_std_high if climate_std_high > 0 else 0
    low_z_score = abs(forecast_low - climate_avg_low) / climate_std_low if climate_std_low > 0 else 0
    
    # Model convergence is higher when forecasts are within 1.5 std devs of normal
    # and when the diurnal range is reasonable
    range_forecast = forecast_high - forecast_low
    range_normal = climate_avg_high - climate_avg_low
    range_ratio = range_forecast / range_normal if range_normal > 0 else 1.0
    
    # Convergence score: higher when forecasts are moderate and range is normal
    convergence_score = 1.0
    if high_z_score > 1.5:
        convergence_score *= (2.0 / (high_z_score + 0.5))
    if low_z_score > 1.5:
        convergence_score *= (2.0 / (low_z_score + 0.5))
    if abs(range_ratio - 1.0) > 0.3:
        convergence_score *= (1.3 / (abs(range_ratio - 1.0) + 1.0))
    
    # Only trade when convergence is high (>0.6)
    if convergence_score < 0.6:
        return {}
    
    # Parse market buckets
    high_buckets = []
    low_buckets = []
    
    for bucket in market_data.keys():
        range_match = re.search(r"(\d+)\s*[-\u2013]\s*(\d+)", bucket)
        if not range_match:
            continue
            
        bucket_low = float(range_match.group(1))
        bucket_high = float(range_match.group(2))
        
        if "high" in bucket.lower():
            high_buckets.append((bucket, bucket_low, bucket_high))
        elif "low" in bucket.lower():
            low_buckets.append((bucket, bucket_low, bucket_high))
    
    if not high_buckets and not low_buckets:
        return {}
    
    predictions = {}
    
    def calculate_market_implied_volatility(buckets, forecast_temp, climate_std):
        """Calculate implied volatility from market bucket spreads"""
        total_prob_weight = 0
        weighted_variance = 0
        
        for bucket_name, bucket_low, bucket_high in buckets:
            if bucket_name in market_data:
                bucket_center = (bucket_low + bucket_high) / 2
                bucket_prob = market_data[bucket_name]["price"] / 100.0
                bucket_variance = ((bucket_center - forecast_temp) ** 2) * bucket_prob
                
                total_prob_weight += bucket_prob
                weighted_variance += bucket_variance
        
        if total_prob_weight > 0.5:  # At least 50% probability covered
            market_variance = weighted_variance / total_prob_weight
            return math.sqrt(market_variance)
        return climate_std  # Default to climate std if insufficient market data
    
    def find_consensus_buckets(buckets, forecast_temp, convergence_threshold=3.0):
        """Find buckets close to the converged forecast"""
        consensus_buckets = []
        for bucket_name, bucket_low, bucket_high in buckets:
            bucket_center = (bucket_low + bucket_high) / 2
            distance = abs(bucket_center - forecast_temp)
            if distance <= convergence_threshold:
                consensus_buckets.append((bucket_name, bucket_low, bucket_high, distance))
        return consensus_buckets
    
    # Calculate market implied volatility for highs
    if high_buckets:
        market_vol_high = calculate_market_implied_volatility(high_buckets, forecast_high, climate_std_high)
        
        # Historical forecast error for convergent scenarios is typically lower
        convergent_error_high = climate_std_high * 0.6  # 40% reduction from normal uncertainty
        
        # If market volatility exceeds convergent forecast error, bet on consensus buckets
        if market_vol_high > convergent_error_high * 1.2:  # 20% threshold
            vol_excess = (market_vol_high - convergent_error_high) / convergent_error_high
            
            consensus_high_buckets = find_consensus_buckets(high_buckets, forecast_high)
            for bucket_name, bucket_low, bucket_high, distance in consensus_high_buckets:
                # Higher confidence for better convergence and larger vol excess
                base_confidence = convergence_score * min(vol_excess, 1.0) * 0.8
                distance_factor = max(0.4, 1.0 - distance / 6.0)
                
                confidence = base_confidence * distance_factor
                confidence = max(0.2, min(confidence, 0.9))
                
                predictions[bucket_name] = {"confidence": confidence, "side": "yes"}
    
    # Calculate market implied volatility for lows
    if low_buckets:
        market_vol_low = calculate_market_implied_volatility(low_buckets, forecast_low, climate_std_low)
        
        # Historical forecast error for convergent scenarios
        convergent_error_low = climate_std_low * 0.6
        
        # If market volatility exceeds convergent forecast error, bet on consensus buckets
        if market_vol_low > convergent_error_low * 1.2:
            vol_excess = (market_vol_low - convergent_error_low) / convergent_error_low
            
            consensus_low_buckets = find_consensus_buckets(low_buckets, forecast_low)
            for bucket_name, bucket_low, bucket_high, distance in consensus_low_buckets:
                base_confidence = convergence_score * min(vol_excess, 1.0) * 0.8
                distance_factor = max(0.4, 1.0 - distance / 6.0)
                
                confidence = base_confidence * distance_factor
                confidence = max(0.2, min(confidence, 0.9))
                
                predictions[bucket_name] = {"confidence": confidence, "side": "yes"}
    
    return predictions