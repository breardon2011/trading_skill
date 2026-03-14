# Self-Evolving Trading Strategy Skill

An autonomous agent that discovers, backtests, and evolves profitable trading strategies through iterative hypothesis testing — inspired by Karpathy's [autoresearch](https://github.com/karpathy/autoresearch).

## How It Works

```
┌─────────────────────────────────────────────────────┐
│  1. Decide Phase (explore / exploit / pivot)        │
│  2. Generate 3-5 hypotheses via Claude              │
│  3. Rewrite strategy.py (rule-based or ML)          │
│  4. Walk-forward backtest on real Kalshi data        │
│  5. Pitfall detection (overfit, look-ahead, etc.)   │
│  6. Senior quant PM reflection + diagnosis          │
│  7. Git ratchet: commit if improved, revert if not  │
│  8. Feed reflection back → next iteration           │
└─────────────────────────────────────────────────────┘
```

## Self-Correction in Action

Real output from a 2-iteration run on Austin climate markets:

**Iteration 1 — Failure:**
- Hypothesis: "Spring Shoulder Season Regime Detection"
- Result: 2 trades, Sharpe -47.6
- Pitfall detected: `small_sample`
- Reflection: *"Abandon seasonal regime detection entirely. Instead, implement a simple forecast error mean reversion strategy."*
- Action: **Reverted**

**Iteration 2 — Success (informed by reflection):**
- Hypothesis: "Forecast Error Volatility Signal"
- Result: OOS Sharpe **1.038**, +$13.71 profit
- Reflection: *"You have a real volatility edge but are using toy calibration. Replace hardcoded volatility with empirical percentile mapping."*
- Action: **Committed** — new best strategy

The agent read its own failure diagnosis, pivoted approach, and found a profitable strategy in the next iteration.

## Usage

```bash
# Single iteration (quick test)
python3.9 main.py --single-iteration --cities AUS

# Run 10 autonomous iterations
python3.9 main.py --max-iterations 10 --cities AUS CHI

# Run overnight (infinite loop)
python3.9 main.py --cities AUS CHI DEN MIA --sleep 5
```

**Steer the agent** by editing `program.md` in plain English:
```markdown
## Current Objective
Focus on ML strategies using gradient boosting.
Only trade when forecast error > 2 std devs from normal.
```

## Extending to Other Markets

The architecture is market-agnostic. To apply to a new market:

1. **Data loader** — Swap `real_data_loader.py` to pull from a different source (crypto, sports, elections)
2. **Strategy contract** — `predict()` signature stays the same: input data → output `{bucket: {confidence, side}}`
3. **program.md** — Update research directives for the new domain
4. **Backtester** — Adjust fee structure and evaluation thresholds in `config.py`

The self-improvement loop, pitfall detection, reflection, and git ratchet all transfer unchanged.

## What Makes This Different

| Feature | ChatGPT / Claude Chat | Native OpenClaw | This Skill |
|---------|----------------------|-----------------|------------|
| **Autonomous loop** | Manual copy-paste | Yes | Yes |
| **Real market data** | No | Yes | Yes |
| **Walk-forward backtest** | No | Yes | Yes |
| **ML strategy evolution** | No | No | Yes (train/predict) |
| **Pitfall detection** | No | No | 8 checks (overfit, look-ahead, small sample, ML overfit, etc.) |
| **Quant PM reflection** | Generic advice | Basic | Senior PM-caliber diagnosis with specific next steps |
| **Reflection → next iteration** | No memory | No | Yes — reflections feed into hypothesis generation |
| **program.md steering** | N/A | N/A | Karpathy-style natural language research direction |
| **Git ratchet** | No | Yes | Yes — only improvements survive |
| **Extensible to other markets** | No | Hardcoded | Modular data loader + config |

**Key edge:** The reflection loop. Most tools generate strategies but don't learn from failures. This system performs post-trade analysis like a senior quant PM, feeds those insights back, and the next iteration avoids repeating mistakes. Over 10+ iterations, this compounds into meaningfully better strategies.

## Architecture

```
main.py              — Orchestrator loop
idea_engine.py       — Claude-powered hypothesis gen, strategy modification, reflection
backtester.py        — Walk-forward validation + ML train() support
strategy.py          — Mutable target (agent rewrites this each iteration)
program.md           — Human steering file (Karpathy-style)
pitfall_detector.py  — 8 research quality checks
research_journal.py  — Audit trail (JOURNAL.md + experiment_log.tsv)
real_data_loader.py  — Kalshi market data with VWAP pricing
config.py            — Cities, thresholds, model config
```

## Requirements

```
anthropic, numpy, pandas, scikit-learn, xgboost, python-dotenv, requests
```

Set `ANTHROPIC_API_KEY` in `.env`. Uses `claude-sonnet-4-20250514` by default.
