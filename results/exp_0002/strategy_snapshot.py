"""
Alert-Driven Volatility Expansion Strategy
When NWS weather alerts (heat warnings, freeze warnings, etc.) cause markets to overconcentrate 
probability in extreme buckets while underpricing moderate outcomes. Alert psychology creates 
binary thinking - either extreme temps or normal - missing the fat-tailed nature of temperature 
distributions during alert periods.
"""
import re
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    forecast_low = weather_data.get("forecast_low")
    climate_normals = weather_data.get("climate_normals", {})
    precipitation = weather_data.get("precipitation")
    max_wind = weather_data.get("max_wind")
    
    if forecast_high is None or forecast_low is None or not climate_normals:
        return {}
    
    # Get climate parameters
    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_avg_low = climate_normals.get("avg_low", 50)
    climate_std_high = climate_normals.get("std_high", 8.0)
    climate_std_low = climate_normals.get("std_low", 6.0)
    
    # Detect alert conditions based on temperature extremes and weather conditions
    # Simulate NWS alert logic: heat warnings, freeze warnings, storm alerts
    
    # Heat alert triggers: typically issued when temps > 95F or 10F+ above normal
    heat_alert = forecast_high > 95 or forecast_high > (climate_avg_high + 10)
    
    # Freeze alert triggers: typically issued when temps < 32F or unusually cold
    freeze_alert = forecast_low < 32 or forecast_low < (climate_avg_low - 15)
    
    # Storm/wind alerts: high precipitation or wind
    storm_alert = (precipitation is not None and precipitation > 1.0) or (max_wind is not None and max_wind > 25)
    
    # Any alert condition active
    alert_active = heat_alert or freeze_alert or storm_alert
    
    if not alert_active:
        return {}
    
    # Calculate climatological extremity (z-scores)
    high_z_score = (forecast_high - climate_avg_high) / climate_std_high if climate_std_high > 0 else 0
    low_z_score = (forecast_low - climate_avg_low) / climate_std_low if climate_std_low > 0 else 0
    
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
    
    def is_extreme_bucket(bucket_center, forecast_temp, threshold_distance=15):
        """Identify extremely distant buckets from forecast"""
        return abs(bucket_center - forecast_temp) > threshold_distance
    
    def is_moderate_adjacent_bucket(bucket_center, forecast_temp, min_distance=3, max_distance=10):
        """Identify moderate buckets adjacent to forecast range"""
        distance = abs(bucket_center - forecast_temp)
        return min_distance <= distance <= max_distance
    
    # Alert intensity scoring
    alert_intensity = 0
    if heat_alert:
        alert_intensity += min(2.0, max(0.5, (forecast_high - 95) / 10)) if forecast_high > 95 else 0.5
        alert_intensity += min(1.5, max(0.3, (forecast_high - climate_avg_high - 10) / 5)) if forecast_high > climate_avg_high + 10 else 0
    
    if freeze_alert:
        alert_intensity += min(2.0, max(0.5, (32 - forecast_low) / 10)) if forecast_low < 32 else 0.5
        alert_intensity += min(1.5, max(0.3, (climate_avg_low - 15 - forecast_low) / 5)) if forecast_low < climate_avg_low - 15 else 0
    
    if storm_alert:
        if precipitation is not None and precipitation > 1.0:
            alert_intensity += min(1.0, precipitation / 3.0)
        if max_wind is not None and max_wind > 25:
            alert_intensity += min(1.0, (max_wind - 25) / 20)
    
    alert_intensity = min(alert_intensity, 3.0)  # Cap at 3.0
    
    # Process high temperature buckets
    if high_buckets and heat_alert:
        # Check if forecast is truly climatologically extreme (>2 std devs)
        truly_extreme = abs(high_z_score) > 2.0
        
        # If alert active but not truly extreme, fade extreme buckets and back moderate ones
        for bucket_name, bucket_low, bucket_high in high_buckets:
            if bucket_name not in market_data:
                continue
                
            bucket_center = (bucket_low + bucket_high) / 2
            market_price = market_data[bucket_name]["price"]
            
            # Strategy: fade overpriced extreme buckets, back underpriced moderate buckets
            if is_extreme_bucket(bucket_center, forecast_high):
                if market_price > 25 and not truly_extreme:  # Market overpricing extreme outcome
                    confidence = min(0.8, alert_intensity / 3.0 * 0.6 + 0.2)
                    predictions[bucket_name] = {"confidence": confidence, "side": "no"}
            
            elif is_moderate_adjacent_bucket(bucket_center, forecast_high):
                if market_price < 40:  # Market underpricing moderate adjacent outcome
                    # Higher confidence when forecast is near alert boundary but not extreme
                    boundary_factor = 1.5 if not truly_extreme else 0.8
                    confidence = min(0.8, alert_intensity / 3.0 * 0.5 * boundary_factor + 0.3)
                    predictions[bucket_name] = {"confidence": confidence, "side": "yes"}
    
    # Process low temperature buckets
    if low_buckets and freeze_alert:
        truly_extreme = abs(low_z_score) > 2.0
        
        for bucket_name, bucket_low, bucket_high in low_buckets:
            if bucket_name not in market_data:
                continue
                
            bucket_center = (bucket_low + bucket_high) / 2
            market_price = market_data[bucket_name]["price"]
            
            if is_extreme_bucket(bucket_center, forecast_low):
                if market_price > 25 and not truly_extreme:
                    confidence = min(0.8, alert_intensity / 3.0 * 0.6 + 0.2)
                    predictions[bucket_name] = {"confidence": confidence, "side": "no"}
            
            elif is_moderate_adjacent_bucket(bucket_center, forecast_low):
                if market_price < 40:
                    boundary_factor = 1.5 if not truly_extreme else 0.8
                    confidence = min(0.8, alert_intensity / 3.0 * 0.5 * boundary_factor + 0.3)
                    predictions[bucket_name] = {"confidence": confidence, "side": "yes"}
    
    # For storm alerts, general volatility expansion strategy
    if storm_alert and not (heat_alert or freeze_alert):
        # Storm alerts create temperature forecast uncertainty, back moderate ranges
        for bucket_list, forecast_temp in [(high_buckets, forecast_high), (low_buckets, forecast_low)]:
            for bucket_name, bucket_low, bucket_high in bucket_list:
                if bucket_name not in market_data:
                    continue
                    
                bucket_center = (bucket_low + bucket_high) / 2
                market_price = market_data[bucket_name]["price"]
                
                if is_moderate_adjacent_bucket(bucket_center, forecast_temp, 2, 8):
                    if market_price < 35:
                        confidence = min(0.6, alert_intensity / 3.0 * 0.4 + 0.2)
                        predictions[bucket_name] = {"confidence": confidence, "side": "yes"}
    
    return predictions