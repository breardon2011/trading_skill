"""
P1 — Regime Tagger: Classifies weather regimes for KDEN.
Regimes: cold_front, chinook, heat_dome, clear.
The regime label is the most important contextual field in every trade record.
"""

from typing import Optional


REGIMES = ["cold_front", "chinook", "heat_dome", "clear"]


def tag_regime(
    tmpf_now: Optional[float],
    tmpf_6h_ago: Optional[float],
    wind_dir: Optional[float],
    wind_speed_kt: Optional[float],
    sky_cover: Optional[str],
) -> str:
    """Classify the current weather regime based on observations.

    Args:
        tmpf_now: Current temperature in °F
        tmpf_6h_ago: Temperature 6 hours ago in °F
        wind_dir: Wind direction in degrees (0-360)
        wind_speed_kt: Wind speed in knots
        sky_cover: Sky cover code (CLR, FEW, SCT, BKN, OVC)

    Returns:
        One of: cold_front, chinook, heat_dome, clear
    """
    if tmpf_now is None or tmpf_6h_ago is None:
        return "clear"  # default when data is missing

    temp_trend_6h = tmpf_now - tmpf_6h_ago
    wind_dir = wind_dir or 0
    wind_speed_kt = wind_speed_kt or 0

    # Cold front: rapid cooling + northwesterly winds
    if temp_trend_6h < -8 and 270 <= wind_dir <= 360:
        return "cold_front"

    # Chinook: rapid warming + westerly winds (downslope effect at KDEN)
    # This is the trap case — bias INVERTS during chinook events
    if temp_trend_6h > 10 and 240 <= wind_dir <= 310 and wind_speed_kt > 15:
        return "chinook"

    # Heat dome: clear skies + high temps + light winds
    if (
        tmpf_now is not None
        and tmpf_now > 90
        and sky_cover in ("CLR", "FEW", None)
        and wind_speed_kt < 10
    ):
        return "heat_dome"

    return "clear"


def tag_regime_from_obs(observations: list[dict]) -> str:
    """Tag regime from a list of ASOS observations (most recent first).
    Expects observations sorted by time descending.
    """
    if not observations:
        return "clear"

    latest = observations[0]

    # Find observation from ~6 hours ago
    obs_6h = None
    if len(observations) > 6:
        obs_6h = observations[min(6, len(observations) - 1)]

    tmpf_now = latest.get("tmpf")
    tmpf_6h_ago = obs_6h.get("tmpf") if obs_6h else None
    wind_dir = latest.get("drct")
    wind_speed = latest.get("sknt")
    sky_cover = latest.get("skyc1")

    return tag_regime(tmpf_now, tmpf_6h_ago, wind_dir, wind_speed, sky_cover)


def apply_sub_regime_splits(
    base_regime: str,
    nws_forecast: float,
    semantic: dict,
) -> str:
    """Apply Claude-defined sub-regime splits on top of the base regime.

    Claude can define splits in semantic memory like:
    "regime_splits": {
        "clear": {
            "field": "nws_forecast",
            "splits": [
                {"op": "<", "threshold": 40, "sub_regime": "clear_cold"},
                {"op": ">=", "threshold": 50, "sub_regime": "clear_warm"},
            ],
            "default_sub_regime": "clear_neutral"
        }
    }

    If no split is defined for a regime, returns the base regime unchanged.
    """
    splits = semantic.get("regime_splits", {})
    regime_split = splits.get(base_regime)

    if not regime_split:
        return base_regime

    for rule in regime_split.get("splits", []):
        op = rule.get("op", ">=")
        threshold_val = rule.get("threshold", 0)

        if op == "<" and nws_forecast < threshold_val:
            return rule.get("sub_regime", base_regime)
        elif op == ">=" and nws_forecast >= threshold_val:
            return rule.get("sub_regime", base_regime)

    return regime_split.get("default_sub_regime", base_regime)


def describe_regime(regime: str) -> str:
    """Human-readable description of a regime for reflection prompts."""
    descriptions = {
        "cold_front": "Cold front passage — rapid cooling, NW winds. NWS typically overshoots high temp forecast by 3-5°F due to GFS boundary layer cold advection underestimation.",
        "chinook": "Chinook downslope warming — rapid heating, W winds >15kt. NWS UNDERESTIMATES high temp. Bias inverts vs normal correction.",
        "heat_dome": "High-pressure heat dome — clear skies, light winds, temps >90°F. Urban heat island amplifies above forecast.",
        "clear": "No dominant synoptic regime. Standard NWS bias corrections apply.",
        "clear_warm": "Clear regime, NWS forecast ≥50°F — NWS tends to undershoot due to chinook-adjacent downslope warming.",
        "clear_cold": "Clear regime, NWS forecast <40°F — NWS tends to overshoot due to stable boundary layer.",
        "clear_neutral": "Clear regime, NWS forecast 40-50°F — minimal consistent bias.",
    }
    return descriptions.get(regime, f"Sub-regime of {regime.split('_')[0]}.")
