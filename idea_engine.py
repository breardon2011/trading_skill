"""
Claude-Powered Hypothesis Generator for Climate Trading.
Adapted from openclaw/autoresearch/research_brain.py.
"""

import os
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env", override=True)

from config import DEFAULT_MODEL, DATA_CACHE_DIR, STRATEGY_FILE, PROGRAM_FILE

try:
    import anthropic
    HAS_ANTHROPIC = True
except ImportError:
    HAS_ANTHROPIC = False

DISCOVERY_CACHE = DATA_CACHE_DIR / "research_discoveries.json"


def _read_program() -> str:
    """Read the program.md steering file if it exists."""
    if PROGRAM_FILE.exists():
        return PROGRAM_FILE.read_text()
    return ""


def _get_client():
    if not HAS_ANTHROPIC:
        return None
    api_key = os.getenv("ANTHROPIC_API_KEY")
    return anthropic.Anthropic(api_key=api_key) if api_key else None


def _call_claude(system: str, user: str, model: str = DEFAULT_MODEL, max_tokens: int = 4096) -> Optional[str]:
    client = _get_client()
    if not client:
        return None
    try:
        resp = client.messages.create(
            model=model, max_tokens=max_tokens, system=system,
            messages=[{"role": "user", "content": user}],
        )
        return resp.content[0].text.strip()
    except Exception as e:
        print(f"  [idea_engine] API error: {e}")
        return None


# =============================================================================
# HYPOTHESIS GENERATION
# =============================================================================

def generate_hypotheses(
    experiment_history: str,
    current_strategy: str,
    available_data_sources: List[str],
    best_sharpe: float,
    phase: str = "explore",
) -> List[Dict]:
    """
    Generate 3-5 ranked hypotheses for new climate trading strategies.

    Returns list of dicts with: title, rationale, data_sources, implementation_sketch, expected_edge
    """
    system = """You are a senior quantitative researcher at a weather derivatives desk (Citadel/Two Sigma caliber).
You study Kalshi climate prediction markets (KXHIGHT*/KXLOWT* tickers) where contracts settle on NWS reports.

Your expertise spans:
- **Meteorology**: NWP models (GFS, ECMWF, NAM, HRRR), model biases, ensemble spread, verification scores
- **Climatology**: seasonal patterns, urban heat islands, climate normals, teleconnections (ENSO, NAO, PNA)
- **Market microstructure**: prediction market efficiency, behavioral biases, informed vs. noise traders
- **Statistical methods**: Brier score, CRPS, temperature distribution modeling, regime detection, copulas
- **ML for small data**: The backtester supports optional train() for sklearn/xgboost. ~250 training samples
  means simple models only (max_depth<=3, n_estimators<=50). Regularize heavily. Feature engineering > model complexity.

CRITICAL INSIGHT: Kalshi weather markets are already semi-efficient. NWS forecasts are public information.
The edge comes from BETTER PROBABILITY CALIBRATION than the market, not better point forecasts.
Specifically:
- Markets often over-concentrate probability in the "most likely" bucket (70%+ when true prob is 50%)
- Tail probabilities are systematically underpriced in extreme weather events
- Seasonal transitions (spring/fall) create calibration gaps as market makers lag climate normals
- The 7% Kalshi fee means you need >7% edge per trade to be profitable

LEARN FROM FAILURES: Read the experiment history carefully. If the last 5 strategies all lost money
with the same pattern (e.g., wrong forecast_std, poor bucket selection), DON'T repeat the same mistake.
Each hypothesis must address a SPECIFIC failure mode from past experiments.

Return a JSON array of hypotheses. Each must be specific enough to implement as code."""

    program_text = _read_program()
    if program_text:
        program_text = f"\nResearch program directives:\n```\n{program_text}\n```"
    else:
        program_text = ""

    user = f"""Current research state:
- Best OOS Sharpe so far: {best_sharpe:.3f}
- Research phase: {phase}
- Available data: {', '.join(available_data_sources)}

Recent experiment history:
```
{experiment_history}
```

Current strategy (abbreviated):
```python
{current_strategy[:1500]}
```

Generate 3-5 NEW hypotheses ranked by expected profitability. For each:
1. **title**: Short descriptive name
2. **rationale**: Why this should work (cite meteorological or market principles)
3. **data_sources**: Which data sources to use
4. **implementation_sketch**: How to modify predict() function (2-4 sentences)
5. **expected_edge**: Estimated edge in percentage points above 7% fee
6. **risk**: What could make this fail

IMPORTANT: Review the reflection insights from previous experiments carefully. Build on what worked, avoid repeating failures.

CONSTRAINT: The predict() function receives these inputs:
- weather_data: forecast_high, forecast_low, precipitation, max_wind, month, climate_normals (avg_high, avg_low, std_high, std_low)
- market_data: Dict[bucket_code, {{price: int_cents, strike: float, floor_strike: float, cap_strike: float, strike_type: str, volume: int, vwap: float_or_None}}]
  - EXCLUSIVE RANGE contracts: exactly ONE bucket wins per day
  - "T83" (strike_type="less"): temp < cap_strike (bottom bucket)
  - "B87.5" (strike_type="between"): floor_strike <= temp < cap_strike
  - "T90" (strike_type="greater"): temp >= floor_strike (top bucket)
  - Price uses pre-settlement VWAP (realistic trading prices)
- The strategy MUST generate trades on most days. If it's too selective it will have 0 trades and score 0.

ML OPTION: The strategy can OPTIONALLY define a train(training_data, city) function.
If defined, the backtester calls train() on in-sample data (~250 days) before running predict() on OOS data.
Each training record has: weather_data, market_data, actual_outcome (with actual_high, actual_low).
predict() can use a module-level global model trained by train(). Available packages: sklearn, xgboost, numpy.

{program_text}

Return as JSON array only. No markdown fences."""

    text = _call_claude(system, user, max_tokens=3000)
    if not text:
        return _fallback_hypotheses(phase)

    try:
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
        if text.endswith("```"):
            text = text.rsplit("\n", 1)[0]
        hypotheses = json.loads(text)
        if not isinstance(hypotheses, list):
            hypotheses = [hypotheses]
        return hypotheses
    except json.JSONDecodeError:
        return [{"title": "Raw idea", "rationale": text[:500], "data_sources": [], "implementation_sketch": ""}]


def _fallback_hypotheses(phase: str) -> List[Dict]:
    """Fallback hypotheses when Claude API is unavailable."""
    if phase == "explore":
        return [
            {
                "title": "Forecast Ensemble Spread",
                "rationale": "When multiple forecast models disagree, market is likely mispriced. Use NWS + Open-Meteo divergence as signal.",
                "data_sources": ["nws_forecast", "open_meteo_forecast"],
                "implementation_sketch": "Compare NWS and Open-Meteo high forecasts. If they differ by >5F, trade the average. If they agree, increase confidence.",
                "expected_edge": "3-5%",
                "risk": "Both models may use same underlying NWP data",
            },
            {
                "title": "Climate Normal Deviation",
                "rationale": "When forecast deviates significantly from climate normals, market overreacts. Fade the extreme.",
                "data_sources": ["climate_normals", "nws_forecast"],
                "implementation_sketch": "If forecast is >2 std devs from normal, bet on regression. If within 1 std, trust the forecast.",
                "expected_edge": "2-4%",
                "risk": "Genuine extreme events do happen",
            },
        ]
    else:
        return [
            {
                "title": "Parameter Refinement",
                "rationale": "Tune confidence thresholds and edge requirements based on recent results.",
                "data_sources": ["current"],
                "implementation_sketch": "Adjust the edge threshold from 0.07 to 0.10 and confidence scaling.",
                "expected_edge": "1-2%",
                "risk": "Overfitting to recent data",
            },
        ]


# =============================================================================
# STRATEGY MODIFICATION VIA CLAUDE
# =============================================================================

def modify_strategy(
    current_strategy: str,
    hypothesis: Dict,
    experiment_history: str,
    phase: str = "explore",
) -> Optional[str]:
    """
    Use Claude to modify strategy.py based on a hypothesis.
    Returns new strategy.py contents, or None on failure.
    """
    system = f"""You are a quantitative climate trading programmer. Your ONLY job is to modify the
predict() function in strategy.py to implement a specific hypothesis.

RULES:
1. Return ONLY the complete Python code for strategy.py. No markdown, no explanation.
2. The code must export a function: predict(city, date, weather_data, market_data) -> Dict
3. weather_data keys (ALL guaranteed to exist):
   - "forecast_high": float (NWS forecast high temp in F, with ~3F noise)
   - "forecast_low": float (NWS forecast low temp in F, with ~3F noise)
   - "precipitation": float or None (inches)
   - "max_wind": float or None (mph)
   - "month": int (1-12)
   - "climate_normals": dict with keys "avg_high", "avg_low", "std_high", "std_low", "high", "low" (all floats in F)
4. market_data is Dict[bucket_code, {{price: int_cents, strike: float, floor_strike: float, cap_strike: float, strike_type: str, volume: int, result: str, vwap: float_or_None}}]
   - EXCLUSIVE RANGE contracts: exactly ONE bucket wins per day
   - "T83" with strike_type="less" = temp < 83F (bottom bucket)
   - "B87.5" with strike_type="between" = temp between floor_strike and cap_strike (e.g., 87-88F)
   - "T90" with strike_type="greater" = temp >= 90F (top bucket)
   - Price is VWAP from pre-settlement trades in cents (1-99)
   - Strategy should model the temperature probability DISTRIBUTION across ranges
5. Return Dict[bucket, {{confidence: float 0-1, side: "yes"|"no"}}]
   - Empty dict means no trade. The strategy MUST return trades on most days to be useful.
   - confidence is used to scale position size (0.1 = 1 contract, 1.0 = 10 contracts)
   - Trade 1-2 contracts max per day (not all buckets)
6. NEVER use actual_high/actual_low in predictions (that's look-ahead bias!)
7. Make ONE focused change per iteration. Don't rewrite everything.
8. Keep the code simple and readable. Fewer parameters = less overfit risk.
9. CRITICAL: The strategy must generate trades! If thresholds are too tight, no trades happen and the strategy scores 0. Start with loose thresholds and tighten later.
10. OPTIONAL ML MODE: You can define an additional function:
    def train(training_data: List[Dict], city: str):
        Each record in training_data has:
        - "date": str (YYYY-MM-DD)
        - "city": str
        - "weather_data": {{forecast_high, forecast_low, precipitation, max_wind, month, climate_normals}}
        - "market_data": {{bucket: {{price, volume, ...}}}}
        - "actual_outcome": {{"actual_high": float, "actual_low": float}}  <- ONLY available in training!
        Store your trained model as a module-level global variable.
        predict() can then use this global model for inference.
        Available ML packages: sklearn, xgboost, numpy, pandas.
11. If using ML, keep models simple: LogisticRegression, GradientBoosting with max_depth<=3, <=50 estimators.
    Training data is small (~250 rows) so complex models WILL overfit.
12. ML strategies MUST handle the case where train() hasn't been called yet (predict() should return {{}} if model is None).

13. EXAMPLE of real market_data for one day (Austin, actual_temp=88F):
    {{
      "T83": {{"price": 6, "strike": 83.0, "floor_strike": None, "cap_strike": 83, "strike_type": "less", "volume": 50}},
      "B83.5": {{"price": 9, "strike": 83.0, "floor_strike": 83, "cap_strike": 84, "strike_type": "between", "volume": 100}},
      "B85.5": {{"price": 11, "strike": 85.0, "floor_strike": 85, "cap_strike": 86, "strike_type": "between", "volume": 80}},
      "B87.5": {{"price": 53, "strike": 87.0, "floor_strike": 87, "cap_strike": 88, "strike_type": "between", "volume": 200}},
      "B89.5": {{"price": 6, "strike": 89.0, "floor_strike": 89, "cap_strike": 90, "strike_type": "between", "volume": 70}},
      "T90": {{"price": 1, "strike": 90.0, "floor_strike": 90, "cap_strike": None, "strike_type": "greater", "volume": 30}}
    }}
    Note: floor_strike is None for "less" type (bottom), cap_strike is None for "greater" type (top).
    Use floor_strike and cap_strike (NOT the bucket code) to determine range boundaries.
14. YOUR STRATEGY MUST HANDLE: None values in floor_strike/cap_strike, and must use
    strike_type to determine if a bucket is "less" (bottom), "between" (middle), or "greater" (top).

Research phase: {phase}
- explore: Try bold, creative approaches
- exploit: Small refinements to what works
- pivot: Completely different approach
- reflect: Review and simplify"""

    title = hypothesis.get("title", "unnamed")
    rationale = hypothesis.get("rationale", "")
    sketch = hypothesis.get("implementation_sketch", "")

    program_text = _read_program()
    program_section = f"\nResearch program directives:\n```\n{program_text}\n```\n" if program_text else ""

    user = f"""Implement this hypothesis:

**{title}**
Rationale: {rationale}
Implementation: {sketch}

Current strategy.py:
```python
{current_strategy}
```

Recent results:
```
{experiment_history[:1500]}
```
{program_section}
Return the complete modified strategy.py code."""

    text = _call_claude(system, user, max_tokens=4096)
    if not text:
        return _fallback_modify_strategy(current_strategy, hypothesis)

    # Strip markdown fences
    if text.startswith("```python"):
        text = text[len("```python"):].strip()
    if text.startswith("```"):
        text = text[3:].strip()
    if text.endswith("```"):
        text = text[:-3].strip()

    # Validate
    if "def predict" not in text:
        print("  [idea_engine] Response missing 'def predict'. Skipping.")
        return None

    return text


def _fallback_modify_strategy(current_strategy: str, hypothesis: Dict) -> Optional[str]:
    """
    Fallback strategy modification when Claude API is unavailable.
    Applies simple parameter perturbations based on hypothesis title.
    """
    import re
    import random

    title = hypothesis.get("title", "").lower()

    if "ensemble" in title or "spread" in title:
        return '''"""
Climate Trading Strategy — Forecast Ensemble Spread.
Trade when forecast gives clear edge vs market-implied probability.
"""
import re, math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    if forecast_high is None:
        return {}

    forecast_std = 3.5  # Typical forecast uncertainty

    predictions = {}
    best_edge = 0
    best_bucket = None
    best_side = None

    for bucket_code, info in market_data.items():
        strike = info.get("strike") if isinstance(info, dict) else None
        if strike is None:
            m = re.match(r"[BT](\\d+\\.?\\d*)", bucket_code)
            if m: strike = float(m.group(1))
            else: continue

        price = info.get("price", 50) if isinstance(info, dict) else 50
        if price <= 2 or price >= 98:
            continue

        z = (forecast_high - strike) / forecast_std
        our_prob = 1.0 / (1.0 + math.exp(-1.7 * max(-10, min(10, z))))
        market_prob = price / 100.0
        edge = our_prob - market_prob

        if abs(edge) > 0.10 and abs(edge) > abs(best_edge):
            best_edge = edge
            best_bucket = bucket_code
            best_side = "yes" if edge > 0 else "no"

    if best_bucket and abs(best_edge) > 0.12:
        predictions[best_bucket] = {
            "confidence": min(0.8, abs(best_edge)),
            "side": best_side,
        }

    return predictions
'''
    elif "normal" in title or "deviation" in title:
        return '''"""
Climate Trading Strategy — Climate Normal Deviation.
Fade extreme forecasts, trade regression toward climate normals.
"""
import re, math
from typing import Dict


def predict(city: str, date: str, weather_data: Dict, market_data: Dict) -> Dict:
    forecast_high = weather_data.get("forecast_high")
    if forecast_high is None:
        return {}

    normals = weather_data.get("climate_normals", {})
    avg_high = normals.get("avg_high", 65)
    std_high = normals.get("std_high", 8) or 8
    deviation = (forecast_high - avg_high) / std_high

    # Adjust forecast toward normal when extreme
    if abs(deviation) > 2.0:
        adjusted = forecast_high * 0.7 + avg_high * 0.3
    elif abs(deviation) > 1.0:
        adjusted = forecast_high * 0.85 + avg_high * 0.15
    else:
        adjusted = forecast_high

    forecast_std = 3.0

    predictions = {}
    best_edge = 0
    best_bucket = None
    best_side = None

    for bucket_code, info in market_data.items():
        strike = info.get("strike") if isinstance(info, dict) else None
        if strike is None:
            m = re.match(r"[BT](\\d+\\.?\\d*)", bucket_code)
            if m: strike = float(m.group(1))
            else: continue

        price = info.get("price", 50) if isinstance(info, dict) else 50
        if price <= 2 or price >= 98:
            continue

        z = (adjusted - strike) / forecast_std
        our_prob = 1.0 / (1.0 + math.exp(-1.7 * max(-10, min(10, z))))
        market_prob = price / 100.0
        edge = our_prob - market_prob

        if abs(edge) > 0.10 and abs(edge) > abs(best_edge):
            best_edge = edge
            best_bucket = bucket_code
            best_side = "yes" if edge > 0 else "no"

    if best_bucket and abs(best_edge) > 0.12:
        predictions[best_bucket] = {
            "confidence": min(0.8, abs(best_edge)),
            "side": best_side,
        }

    return predictions
'''
    else:
        # Generic parameter tweak
        import random
        lines = current_strategy.split("\n")
        new_lines = []
        modified = False
        for line in lines:
            match = re.search(r'(\d+\.\d+)', line)
            if match and not modified and random.random() < 0.4 and '#' not in line.split(match.group())[0]:
                val = float(match.group())
                delta = random.uniform(-0.05, 0.05)
                new_val = max(0.01, val + delta)
                new_lines.append(line.replace(match.group(), f"{new_val:.2f}", 1))
                modified = True
            else:
                new_lines.append(line)
        if modified:
            return "\n".join(new_lines)
        return None


# =============================================================================
# PHASE MANAGEMENT
# =============================================================================

def decide_phase(
    experiment_count: int,
    experiment_history: str,
    consecutive_failures: int,
    consecutive_improvements: int,
    best_sharpe: float,
) -> Dict:
    """Decide research phase: explore, exploit, pivot, or reflect."""

    system = """You manage an autonomous climate trading research program.
Decide the current research PHASE based on experiment history.

Phases:
- **explore**: Early stage or after pivot. Try diverse approaches. Cast wide net.
- **exploit**: Found something promising. Make small, targeted improvements.
- **pivot**: Current direction exhausted (5+ consecutive failures). Completely change approach.
- **reflect**: Every 10 experiments. Synthesize learnings.
- **deep_dive**: Strong signal found. Stress-test across cities and seasons.

Return valid JSON: {phase, reasoning, directive, temperature}"""

    user = f"""Status:
- Experiments: {experiment_count}
- Best OOS Sharpe: {best_sharpe:.3f}
- Consecutive failures: {consecutive_failures}
- Consecutive improvements: {consecutive_improvements}

History:
```
{experiment_history[:2000]}
```

What phase? What directive?"""

    text = _call_claude(system, user, max_tokens=800)
    if text:
        try:
            if text.startswith("```"):
                text = text.split("\n", 1)[1]
            if text.endswith("```"):
                text = text.rsplit("\n", 1)[0]
            result = json.loads(text)
            for key in ["phase", "reasoning", "directive", "temperature"]:
                if key not in result:
                    return _fallback_phase(experiment_count, consecutive_failures, consecutive_improvements, best_sharpe)
            return result
        except json.JSONDecodeError:
            pass

    return _fallback_phase(experiment_count, consecutive_failures, consecutive_improvements, best_sharpe)


def _fallback_phase(exp_count, consec_fail, consec_improve, best_sharpe) -> Dict:
    if exp_count <= 5:
        return {"phase": "explore", "reasoning": "Early stage", "directive": "Try diverse approaches.", "temperature": 0.9}
    if consec_fail >= 5:
        return {"phase": "pivot", "reasoning": f"{consec_fail} failures", "directive": "Completely change approach.", "temperature": 1.0}
    if consec_improve >= 3 and best_sharpe > 0.3:
        return {"phase": "exploit", "reasoning": "Improving", "directive": "Refine what works.", "temperature": 0.3}
    if exp_count % 10 == 0:
        return {"phase": "reflect", "reasoning": "Periodic review", "directive": "Synthesize learnings.", "temperature": 0.5}
    return {"phase": "explore", "reasoning": "Default", "directive": "Try something new.", "temperature": 0.7}


# =============================================================================
# POST-TRADE REFLECTION (LLM-powered analysis after each iteration)
# =============================================================================

def reflect_on_results(
    hypothesis: Dict,
    strategy_code: str,
    all_city_results: Dict,
    experiment_history: str,
    phase: str = "explore",
) -> Dict:
    """
    Use Claude to analyze backtest results and extract actionable insights.

    Returns dict with:
      - diagnosis: What went right/wrong and why
      - patterns: Observed patterns in winning vs losing trades
      - suggestions: Specific improvements for next iteration
      - confidence: How confident the model is in its analysis (0-1)
      - key_insight: Single most important takeaway
    """
    # Build a detailed trade analysis summary
    trade_summary = _build_trade_summary(all_city_results)

    system = """You are a senior portfolio manager at a top quantitative hedge fund (Two Sigma, Citadel, DE Shaw caliber).
You have 15+ years of experience in weather derivatives, prediction markets, and systematic trading.

Your job: perform BRUTALLY HONEST post-trade analysis. You think like a PM reviewing a junior researcher's work.

## Your Analysis Framework

1. **Signal vs. Noise**: Is this a real edge or p-hacking? Would this survive a 5-year out-of-sample test?
   Look at the Sharpe ratio, number of trades, and IS/OOS consistency.

2. **Market Microstructure**: Are we trading against informed participants? Kalshi weather markets have
   sophisticated players who already incorporate NWS/GFS/ECMWF models. Where exactly is the market wrong?

3. **Calibration Audit**: Compare our probability estimates to empirical hit rates. If we say 60% and
   win 30% of the time, our model is miscalibrated — find out why.

4. **Risk Decomposition**: Break P&L into components: edge quality, position sizing, timing, fees.
   A strategy can have good signals but lose money due to poor sizing or excessive fee drag.

5. **Regime Analysis**: Did the strategy work in some seasons/conditions but fail in others?
   Climate trading has strong seasonal structure — ignoring it is a common rookie mistake.

6. **Concrete Next Step**: Don't give vague advice. Give ONE specific, actionable instruction
   for the next iteration. Example: "Reduce forecast_std from 2.5 to 1.8 based on the observed
   25th-75th percentile forecast error of 1.2°F" — not "improve calibration."

## Output Format
Return valid JSON with these keys:
- diagnosis: 2-3 sentences explaining what happened and the root cause (string)
- patterns: Key statistical patterns observed in wins vs losses (string)
- suggestions: ONE specific actionable change for next iteration (string)
- confidence: How confident you are in your diagnosis, 0.0-1.0 (number)
- key_insight: Single most important takeaway in one sentence (string)"""

    user = f"""## Hypothesis Tested
**{hypothesis.get('title', 'unknown')}**
Rationale: {hypothesis.get('rationale', 'N/A')}

## Strategy Code
```python
{strategy_code[:2000]}
```

## Results by City
{trade_summary}

## Research Phase: {phase}

## Recent History
```
{experiment_history[:1500]}
```

Analyze these results deeply. What worked, what didn't, and why? What should change next?"""

    text = _call_claude(system, user, max_tokens=2000)
    if not text:
        return _fallback_reflection(all_city_results)

    try:
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
        if text.endswith("```"):
            text = text.rsplit("\n", 1)[0]
        result = json.loads(text)
        required = ["diagnosis", "patterns", "suggestions", "confidence", "key_insight"]
        for key in required:
            if key not in result:
                result[key] = "N/A"
        return result
    except json.JSONDecodeError:
        return {
            "diagnosis": text[:500],
            "patterns": "Could not parse structured response",
            "suggestions": "Review raw analysis above",
            "confidence": 0.3,
            "key_insight": text[:200],
        }


def _build_trade_summary(all_city_results: Dict) -> str:
    """Build a detailed trade summary for the reflection prompt."""
    lines = []
    for city, result in all_city_results.items():
        oos = result.get("oos", {})
        is_m = result.get("is", {})
        passed = result.get("passed", False)
        pitfalls = result.get("pitfalls", [])

        lines.append(f"### {city}: {'PASS' if passed else 'FAIL'}")
        lines.append(f"- IS: Sharpe={is_m.get('sharpe_ratio', 0):.3f}, "
                     f"Accuracy={is_m.get('accuracy', 0):.1%}, "
                     f"P&L=${is_m.get('total_pnl', 0):.2f}, "
                     f"Trades={is_m.get('total_trades', 0)}, "
                     f"Win rate={is_m.get('win_rate', 0):.1%}")
        lines.append(f"- OOS: Sharpe={oos.get('sharpe_ratio', 0):.3f}, "
                     f"Accuracy={oos.get('accuracy', 0):.1%}, "
                     f"P&L=${oos.get('total_pnl', 0):.2f}, "
                     f"Trades={oos.get('total_trades', 0)}, "
                     f"Win rate={oos.get('win_rate', 0):.1%}")
        lines.append(f"- Edge: {oos.get('edge_pct', 0):.1f}%, "
                     f"Brier: {oos.get('brier_score', 1):.3f}, "
                     f"Avg confidence: {oos.get('avg_confidence', 0):.3f}")
        if result.get("reasons"):
            lines.append(f"- Rejections: {', '.join(result['reasons'][:3])}")
        if pitfalls:
            lines.append(f"- Pitfalls: {', '.join(p['type'] for p in pitfalls)}")
        lines.append("")

    return "\n".join(lines)


def _fallback_reflection(all_city_results: Dict) -> Dict:
    """Fallback reflection when Claude API is unavailable."""
    total_pnl = 0
    total_trades = 0
    total_wins = 0
    for city, result in all_city_results.items():
        oos = result.get("oos", {})
        total_pnl += oos.get("total_pnl", 0)
        total_trades += oos.get("total_trades", 0)
        total_wins += int(oos.get("accuracy", 0) * oos.get("total_trades", 0))

    win_rate = total_wins / max(total_trades, 1)
    avg_pnl = total_pnl / max(total_trades, 1)

    if total_trades == 0:
        diagnosis = "Strategy generated zero trades. Thresholds too restrictive."
        suggestion = "Lower edge threshold or broaden entry criteria."
    elif win_rate < 0.3:
        diagnosis = f"Win rate {win_rate:.1%} is very low. Strategy systematically mispredicts."
        suggestion = "Check probability calibration. Consider flipping signal direction."
    elif avg_pnl < -0.05:
        diagnosis = f"Avg P&L per trade ${avg_pnl:.2f} is too negative. Losing trades outweigh wins."
        suggestion = "Improve strike selection — trade near-ATM contracts with better calibration."
    else:
        diagnosis = f"Mixed results. {total_trades} trades, {win_rate:.1%} win rate, ${total_pnl:.2f} P&L."
        suggestion = "Focus on the most profitable city/season combination."

    return {
        "diagnosis": diagnosis,
        "patterns": f"Win rate: {win_rate:.1%}, Avg P&L/trade: ${avg_pnl:.2f}",
        "suggestions": suggestion,
        "confidence": 0.4,
        "key_insight": diagnosis,
    }


# =============================================================================
# DISCOVERY CACHE
# =============================================================================

def load_discoveries() -> List[Dict]:
    if not DISCOVERY_CACHE.exists():
        return []
    try:
        return json.loads(DISCOVERY_CACHE.read_text())
    except (json.JSONDecodeError, IOError):
        return []


def save_discoveries(discoveries: List[Dict]):
    DISCOVERY_CACHE.parent.mkdir(parents=True, exist_ok=True)
    DISCOVERY_CACHE.write_text(json.dumps(discoveries, indent=2))
