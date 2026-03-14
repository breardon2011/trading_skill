"""
NWS Conservative Bias Exploitation Strategy
NWS forecasts are systematically conservative to avoid forecast busts. They tend to forecast 
closer to climatology than reality, especially during transition seasons. Markets often anchor 
on these conservative forecasts, creating opportunities when we adjust for known NWS bias patterns.
"""
import re
import math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    forecast_low = weather_data.get("forecast_low")
    climate_normals = weather_data.get("climate_normals", {})
    month = weather_data.get("month", 6)
    
    if forecast_high is None or forecast_low is None or not climate_normals:
        return {}
    
    climate_avg_high = climate_normals.get("avg_high", 70)
    climate_avg_low = climate_normals.get("avg_low", 50)
    climate_std_high = climate_normals.get("std_high", 8.0)
    climate_std_low = climate_normals.get("std_low", 6.0)
    
    # Calculate forecast deviation from climate normals
    high_deviation = forecast_high - climate_avg_high
    low_deviation = forecast_low - climate_avg_low
    
    # NWS bias correction factors
    # NWS tends to underpredict extremes by 10-15%, especially in transition seasons
    transition_months = [3, 4, 5, 9, 10, 11]  # Spring and Fall
    is_transition = month in transition_months
    
    # Base bias correction: NWS pulls forecasts toward climatology
    bias_factor = 1.15 if is_transition else 1.10
    
    # Apply stronger correction for larger deviations (NWS more conservative on extremes)
    high_z_score = high_deviation / climate_std_high if climate_std_high > 0 else 0
    low_z_score = low_deviation / climate_std_low if climate_std_low > 0 else 0
    
    # Increase bias correction for forecasts >1 std dev from normal
    if abs(high_z_score) > 1.0:
        bias_factor = min(1.20, bias_factor * (1.0 + abs(high_z_score) * 0.05))
    if abs(low_z_score) > 1.0:
        bias_factor = min(1.20, bias_factor * (1.0 + abs(low_z_score) * 0.05))
    
    # Bias-corrected forecasts
    if high_deviation > 0:  # Above normal - NWS likely underpredicting
        corrected_high = climate_avg_high + (high_deviation * bias_factor)
    else:  # Below normal - NWS likely overpredicting (less conservative)
        corrected_high = climate_avg_high + (high_deviation / bias_factor)
        
    if low_deviation > 0:  # Above normal - NWS likely underpredicting
        corrected_low = climate_avg_low + (low_deviation * bias_factor)
    else:  # Below normal - NWS likely overpredicting
        corrected_low = climate_avg_low + (low_deviation / bias_factor)
    
    # Parse market buckets and extract strikes
    def extract_strike(bucket_code):
        """Extract temperature strike from bucket code like B87.5 or T90"""
        match = re.search(r'[BT](\d+(?:\.\d+)?)', bucket_code)
        if match:
            return float(match.group(1))
        return None
    
    predictions = {}
    
    for bucket_code, market_info in market_data.items():
        strike = extract_strike(bucket_code)
        if strike is None:
            continue
            
        market_price = market_info["price"]  # Market implied probability in cents
        market_prob = market_price / 100.0
        
        # Use corrected forecast to estimate true probability
        # For high temperature buckets
        if bucket_code.startswith('B') or bucket_code.startswith('T'):
            forecast_temp = corrected_high
            forecast_std = climate_std_high * 0.8  # Reduced uncertainty from bias correction
        else:
            continue  # Skip non-high temperature buckets for now
        
        # Calculate true probability using corrected forecast
        z_score = (strike - forecast_temp) / forecast_std if forecast_std > 0 else 0
        
        # Normal CDF approximation for P(temp >= strike)
        if z_score > 3:
            true_prob = 0.001
        elif z_score < -3:
            true_prob = 0.999
        else:
            # Simple normal CDF approximation
            true_prob = 0.5 * (1.0 - math.erf(z_score / math.sqrt(2)))
        
        # Find mispricing opportunities
        prob_diff = abs(true_prob - market_prob)
        
        # Only trade when we see significant mispricing (>15 percentage points)
        if prob_diff > 0.15:
            # Determine trade direction
            if true_prob > market_prob:
                side = "yes"  # Market underpricing, bet YES
            else:
                side = "no"   # Market overpricing, bet NO
            
            # Calculate confidence based on:
            # 1. Size of mispricing
            # 2. Size of bias correction applied
            # 3. Transition season multiplier
            
            mispricing_strength = min(prob_diff / 0.30, 1.0)  # Cap at 30pp mispricing
            bias_strength = min((bias_factor - 1.0) / 0.10, 1.0)  # Normalize bias factor
            season_multiplier = 1.2 if is_transition else 1.0
            
            base_confidence = mispricing_strength * bias_strength * season_multiplier * 0.7
            confidence = max(0.2, min(base_confidence, 0.9))
            
            predictions[bucket_code] = {
                "confidence": confidence,
                "side": side
            }
    
    return predictions