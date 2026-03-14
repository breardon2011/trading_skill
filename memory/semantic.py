"""
P2 — Semantic Memory: JSON-backed strategy beliefs and bias priors.
Claude reads this before every reflection and writes back updates.
"""

import json
import os
import copy
from datetime import datetime, timezone
from typing import Any

SEMANTIC_PATH = "strategy/semantic_memory.json"

DEFAULT_SEMANTIC = {
    "version": "1.0",
    "last_updated": None,
    "station": "KDEN",
    "bias_corrections": {
        "KDEN": {
            "clear_adj_f": 1.2,
            "cold_front_adj_f": -3.5,
            "chinook_adj_f": 4.8,
            "heat_dome_adj_f": 2.1,
        }
    },
    "regime_confidence_scalers": {
        "clear": 1.0,
        "cold_front": 0.90,
        "chinook": 0.70,
        "heat_dome": 0.90,
    },
    "entry_rules": {
        "min_spread": 0.03,
        "max_spread": 0.08,
        "skip_regimes": [],
    },
    "beliefs": [
        "NWS airport stations have a warm bias of ~1-2°F in clear conditions",
        "Cold front passages cause NWS to overshoot high temp by 3-5°F at continental stations",
        "Chinook events invert the normal bias — NWS underestimates warming",
    ],
}

# Guardrails: bounds on every parameter Claude can modify
# Guardrails: bounds on every parameter Claude can modify
# Bias corrections can be positive (NWS too high) or negative (NWS too low)
PARAM_BOUNDS = {
    "clear_adj_f": (-8.0, 8.0),
    "cold_front_adj_f": (-8.0, 10.0),
    "chinook_adj_f": (-10.0, 8.0),
    "heat_dome_adj_f": (-8.0, 8.0),
    "clear": (0.3, 1.2),
    "cold_front": (0.3, 1.2),
    "chinook": (0.3, 1.2),
    "heat_dome": (0.3, 1.2),
    "min_spread": (0.01, 0.10),
    "max_spread": (0.05, 0.20),
}


def load_semantic(path: str = SEMANTIC_PATH) -> dict:
    """Load semantic memory from disk, or create default."""
    if os.path.exists(path):
        with open(path, "r") as f:
            return json.load(f)

    # Initialize with defaults
    save_semantic(DEFAULT_SEMANTIC, path)
    return copy.deepcopy(DEFAULT_SEMANTIC)


def save_semantic(data: dict, path: str = SEMANTIC_PATH):
    """Save semantic memory to disk."""
    data["last_updated"] = datetime.now(timezone.utc).isoformat()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


def apply_update(semantic: dict, path: str, new_value: Any) -> bool:
    """Apply a single update to semantic memory with guardrail bounds checking.

    Args:
        semantic: The semantic memory dict
        path: Dot-separated path like "bias_corrections.KDEN.cold_front_adj_f"
        new_value: The new value to set

    Returns:
        True if applied, False if rejected by guardrails
    """
    keys = path.split(".")
    param_name = keys[-1]

    # Enforce bounds
    if param_name in PARAM_BOUNDS:
        lo, hi = PARAM_BOUNDS[param_name]
        if isinstance(new_value, (int, float)):
            if new_value < lo or new_value > hi:
                print(f"  GUARDRAIL: {path}={new_value} out of bounds [{lo}, {hi}], clamping")
                new_value = max(lo, min(hi, new_value))

    # Navigate to parent and set
    obj = semantic
    for key in keys[:-1]:
        if key not in obj:
            obj[key] = {}
        obj = obj[key]
    obj[keys[-1]] = new_value
    return True


def bump_version(semantic: dict) -> str:
    """Increment the patch version."""
    parts = semantic["version"].split(".")
    parts[-1] = str(int(parts[-1]) + 1)
    semantic["version"] = ".".join(parts)
    return semantic["version"]


def to_markdown(semantic: dict) -> str:
    """Render semantic memory as markdown for the reflection prompt."""
    lines = [
        f"**Version:** {semantic['version']}",
        f"**Station:** {semantic.get('station', 'KDEN')}",
        "",
        "### Bias Corrections (°F adjustment to NWS forecast)",
    ]

    for station, corrections in semantic.get("bias_corrections", {}).items():
        lines.append(f"**{station}:**")
        for regime, adj in corrections.items():
            lines.append(f"  - {regime}: {adj:+.1f}°F")

    # Conditional rules
    cond_rules = semantic.get("conditional_rules", {})
    if any(rules for rules in cond_rules.values()):
        lines.append("")
        lines.append("### Conditional Rules (override flat correction when matched)")
        for station, regimes in cond_rules.items():
            for regime, rules in regimes.items():
                if rules:
                    lines.append(f"**{station} — {regime}:**")
                    for rule in rules:
                        lines.append(
                            f"  - IF nws_forecast {rule.get('op', '?')} {rule.get('threshold', '?')}°F "
                            f"→ bias = {rule.get('bias_adj_f', 0):+.1f}°F"
                        )

    # Regime splits
    splits = semantic.get("regime_splits", {})
    if splits:
        lines.append("")
        lines.append("### Regime Splits (sub-regime definitions)")
        for regime, split_def in splits.items():
            if split_def:
                lines.append(f"**{regime}** split by {split_def.get('field', '?')}:")
                for rule in split_def.get("splits", []):
                    lines.append(
                        f"  - {rule.get('op', '?')} {rule.get('threshold', '?')}°F → {rule.get('sub_regime', '?')}"
                    )
                lines.append(f"  - default → {split_def.get('default_sub_regime', regime)}")

    lines.append("")
    lines.append("### Regime Confidence Scalers")
    for regime, scaler in semantic.get("regime_confidence_scalers", {}).items():
        lines.append(f"  - {regime}: {scaler:.2f}")

    lines.append("")
    lines.append("### Current Beliefs")
    for belief in semantic.get("beliefs", []):
        lines.append(f"  - {belief}")

    return "\n".join(lines)
