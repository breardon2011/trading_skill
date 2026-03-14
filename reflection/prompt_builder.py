"""
P3 — Reflection Prompt Builder: Assembles the full context for Claude API call.
This is the most important ~80 lines in the project.
"""

import json
from eval.engine import format_worst_trades
from memory.semantic import to_markdown as semantic_to_markdown


def build_reflection_prompt(
    eval_report: dict,
    semantic_store: dict,
    strategy_tree_md: str,
) -> str:
    """Build the full reflection prompt for Claude.

    Passes in:
    - Current semantic memory (what the strategy believes)
    - Strategy research tree (what has been tried/explored)
    - Eval report with regime-sliced Brier scores
    - 20 worst predictions for failure analysis
    """
    worst_formatted = format_worst_trades(eval_report.get("worst_20", []))
    semantic_md = semantic_to_markdown(semantic_store)

    calibration_summary = ""
    cal = eval_report.get("calibration", [])
    if cal:
        calibration_summary = "\n".join(
            f"  Bin [{c['bin_lo']:.1f}-{c['bin_hi']:.1f}]: predicted={c['mean_predicted']:.2f}, actual={c['mean_actual']:.2f}, n={c['count']}"
            for c in cal
        )

    by_regime_str = json.dumps(eval_report.get("by_regime", {}), indent=2)
    by_version_str = json.dumps(eval_report.get("by_version", {}), indent=2)

    return f"""You are the strategy researcher for a Kalshi weather prediction market system.
Target market: KDEN (Denver) daily high temperature contracts.

## How the prediction model works (CRITICAL — read before proposing changes)

The prediction formula is:
  adjusted_forecast = nws_forecast - (bias_correction * regime_scaler)
  P(actual_high >= threshold) = NormalCDF((adjusted_forecast - threshold) / 2.5)

Sign convention for bias_corrections:
- POSITIVE bias_correction = NWS forecasts TOO HIGH → we subtract to correct downward
  Example: If NWS overshoots by 4°F in cold fronts, set cold_front_adj_f = +4.0
- NEGATIVE bias_correction = NWS forecasts TOO LOW → we subtract a negative (add) to correct upward
  Example: If NWS undershoots by 5°F in chinooks, set chinook_adj_f = -5.0

Skip regimes (IMPORTANT — use this aggressively):
- If a regime has Brier near 0.25 (random baseline) after 2+ reflection cycles,
  you SHOULD add it to entry_rules.skip_regimes to stop trading that regime.
  Example: set "path": "entry_rules.skip_regimes", "new_value": ["clear"]
- A regime with bidirectional errors and no consistent bias has NO EDGE.
  Trading it dilutes the strong performance of regimes where we DO have an edge.
- It is MUCH better to skip a no-edge regime than to keep trying corrections that oscillate.
- Skipping a regime is itself a form of self-improvement: knowing what NOT to trade.

Conditional rules (for regime-specific logic):
- If you discover that a regime's bias depends on a condition (e.g., NWS forecast level),
  you can define conditional rules instead of a single flat correction.
- Rules are evaluated in order; the first match is used. If no rule matches, the flat
  bias_correction is used as fallback.
- To add conditional rules, include this in semantic_updates:
  "path": "conditional_rules.KDEN.cold_front",
  "new_value": [
    {{"field": "nws_forecast", "op": "<", "threshold": 30, "bias_adj_f": 0.0}},
    {{"field": "nws_forecast", "op": ">=", "threshold": 30, "bias_adj_f": 4.5}}
  ]
- Supported ops: "<", ">=". Field is always "nws_forecast" (the NWS forecast in °F).
- Use this when you see that a flat correction overcorrects in some conditions and
  undercorrects in others. This is MUCH better than averaging to a mediocre middle value.

Regime splitting (for heterogeneous regimes):
- If a regime has BIMODAL errors (some days positive, some negative) that depend on a
  measurable condition, you can SPLIT it into sub-regimes with separate corrections.
- Each sub-regime gets its own bias_correction and can be independently skipped.
- To define a split, include this in semantic_updates:
  "path": "regime_splits.clear",
  "new_value": {{
    "field": "nws_forecast",
    "splits": [
      {{"op": "<", "threshold": 40, "sub_regime": "clear_cold"}},
      {{"op": ">=", "threshold": 50, "sub_regime": "clear_warm"}}
    ],
    "default_sub_regime": "clear_neutral"
  }}
- Then set bias corrections for each sub-regime:
  "path": "bias_corrections.KDEN.clear_cold_adj_f", "new_value": 2.0
  "path": "bias_corrections.KDEN.clear_warm_adj_f", "new_value": -1.5
- And optionally skip sub-regimes with no edge:
  "path": "entry_rules.skip_regimes", "new_value": ["clear_neutral"]
- Use this when you've observed a regime with 20+ trades and persistent bimodal errors.
  This is the most powerful self-improvement mechanism available.

The "error" column in the worst trades = nws_forecast - actual_high:
- Positive error = NWS was too high → bias_correction should be POSITIVE
- Negative error = NWS was too low → bias_correction should be NEGATIVE

## Current semantic memory (what the strategy currently believes)
{semantic_md}

## Strategy research tree (what has been explored)
{strategy_tree_md}

## Eval report — recent window
- Overall Brier score: {eval_report.get('overall_brier', 'N/A')}
- N trades: {eval_report.get('n_trades', 0)}
- By regime:
{by_regime_str}
- By strategy version:
{by_version_str}
- Calibration:
{calibration_summary}

## 20 worst predictions this window
{worst_formatted}

## Your tasks
1. Identify the dominant failure pattern across the worst predictions.
   Look at the "error" column to understand direction of NWS bias per regime.
2. Hypothesize the root cause — be specific to KDEN meteorology and the regime contexts shown.
3. Propose specific changes to semantic memory (bias corrections, scalers, or beliefs).
   IMPORTANT: Use the sign convention above. Check the error column to determine the correct sign.
   Each change must include a dot-path, new value, and rationale.
4. Identify 1-2 coverage gaps not yet in the strategy tree.
5. Propose 1 frontier hypothesis as a child node of the most relevant existing node.

IMPORTANT constraints:
- Bias correction values must be between -10 and +15
- Confidence scalers must be between 0.3 and 1.2
- Be specific and quantitative in your proposals
- Base your analysis on the actual data shown, not general meteorological knowledge
- Match the SIGN of the bias correction to the SIGN of the average forecast error for that regime

Respond ONLY as valid JSON with this exact structure:
{{
  "failure_pattern": "string describing the dominant pattern",
  "root_cause": "string with specific meteorological hypothesis",
  "semantic_updates": [
    {{
      "path": "bias_corrections.KDEN.cold_front_adj_f",
      "new_value": 4.0,
      "rationale": "NWS error is +4°F in cold fronts (overshoots), so positive correction to subtract"
    }}
  ],
  "belief_updates": [
    "new belief string to add or replace"
  ],
  "coverage_gaps": ["string describing unexplored area"],
  "new_frontier_node": {{
    "hypothesis": "string",
    "parent_id": "existing_node_id",
    "rationale": "string"
  }},
  "expected_brier_delta": -0.02,
  "confidence": "low|medium|high"
}}"""


def build_backtest_reflection_prompt(
    eval_report: dict,
    semantic_store: dict,
    strategy_tree_md: str,
    window_label: str = "backtest window",
) -> str:
    """Variant for historical backtest reflection (same structure, different framing)."""
    base = build_reflection_prompt(eval_report, semantic_store, strategy_tree_md)
    return base.replace(
        "last 7 days",
        window_label,
    )
