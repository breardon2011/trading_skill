# Climate Trading Agent — Research Program

## Current Objective
Find strategies with OOS Sharpe > 1.0 across multiple cities.

## Available Tools
- **Rule-based strategies**: predict() with handcrafted logic (thresholds, if/else)
- **ML strategies**: optional train() + predict() with sklearn/xgboost
- **Data**: NWS forecasts (with ~3F noise), climate normals, synthetic market prices

## Research Directives
1. Start with rule-based strategies to establish baselines
2. After 10+ experiments, try simple ML (logistic regression, gradient boosting)
3. ML models should have <=5 features and strong regularization
4. Always compare ML results against best rule-based baseline
5. If ML overfits (IS Sharpe > 3x OOS Sharpe), simplify the model

## Feature Ideas for ML
- forecast_deviation: (forecast_high - avg_high) / std_high
- range_ratio: (forecast_high - forecast_low) / (avg_high - avg_low)
- month_sin/month_cos: seasonal encoding (sin(2*pi*month/12), cos(2*pi*month/12))
- market_spread: max(price) - min(price) across buckets
- consensus_distance: distance from forecast to highest-priced bucket

## Anti-Patterns to Avoid
- Too many features (>5) on small dataset (~250 training days)
- Tree depth > 3 on small data
- n_estimators > 50 on small data
- Not handling missing data (precipitation, max_wind can be None)
- Forgetting to check `if model is None: return {}` in predict()
- Using actual_high/actual_low in predict() (look-ahead bias!)

## Phase-Specific Guidance
- **explore**: Try both rule-based and ML approaches, cast a wide net
- **exploit**: Tune hyperparameters of best approach, small improvements
- **pivot**: Switch between rule-based and ML, or try entirely new features
- **reflect**: Compare rule-based vs ML performance across experiments
- **deep_dive**: Stress-test best approach across all cities and seasons
