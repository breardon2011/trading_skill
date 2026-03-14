"""
P3 — Strategy Writer: Applies config diffs from reflection output.
Manages versioned strategy configs.
"""

import json
import os
import shutil
from datetime import datetime, timezone

CONFIG_PATH = "strategy/config.json"
CONFIG_HISTORY_DIR = "strategy/history"

DEFAULT_CONFIG = {
    "version": "1.0",
    "strategy_name": "temperature_ladder",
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
    "entry_threshold_by_spread": {
        "tight_lt_0.03": "skip",
        "normal_0.03_0.07": "full_size",
        "wide_gt_0.07": "half_size",
    },
    "prediction_method": "nws_forecast + bias_correction * regime_scaler",
}


def load_config(path: str = CONFIG_PATH) -> dict:
    """Load the current strategy config."""
    if os.path.exists(path):
        with open(path, "r") as f:
            return json.load(f)
    save_config(DEFAULT_CONFIG, path)
    return DEFAULT_CONFIG.copy()


def save_config(config: dict, path: str = CONFIG_PATH):
    """Save config and archive the previous version."""
    os.makedirs(os.path.dirname(path), exist_ok=True)

    # Archive current version before overwriting
    if os.path.exists(path):
        os.makedirs(CONFIG_HISTORY_DIR, exist_ok=True)
        with open(path, "r") as f:
            old = json.load(f)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        archive_path = os.path.join(CONFIG_HISTORY_DIR, f"config_v{old.get('version', '0')}_{ts}.json")
        shutil.copy2(path, archive_path)

    with open(path, "w") as f:
        json.dump(config, f, indent=2)


def apply_reflection_to_config(config: dict, reflection_result: dict) -> dict:
    """Apply semantic updates from a reflection result to the strategy config.
    Mirrors what semantic.py does but for the strategy config layer.
    """
    for update in reflection_result.get("semantic_updates", []):
        path = update["path"]
        new_value = update["new_value"]
        keys = path.split(".")
        obj = config
        for key in keys[:-1]:
            if key not in obj:
                obj[key] = {}
            obj = obj[key]
        obj[keys[-1]] = new_value

    # Bump version
    parts = config["version"].split(".")
    parts[-1] = str(int(parts[-1]) + 1)
    config["version"] = ".".join(parts)

    save_config(config)
    return config
