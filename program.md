# Climate Trading Agent — Research Program

## Current Objective
find long shot bias in climate market on kalshi

## Available Tools
- **Rule-based strategies**: predict() with handcrafted logic (thresholds, if/else)
- **ML strategies**: optional train() + predict() with sklearn/xgboost
- **Data**: NWS forecasts (with ~3F noise), climate normals, synthetic market prices

## Research Directives
1. Start with rule-based strategies to establish baselines
2. After 5+ experiments, try simple ML (logistic regression, gradient boosting)
3. ML models should have <=5 features and strong regularization
4. Always compare ML results against best rule-based baseline

## Anti-Patterns to Avoid
- Too many features (>5) on small dataset
- Using actual_high/actual_low in predict() (look-ahead bias!)
- Not handling missing data
