"""
P4 — Shadow A/B Tester: Paper-trade baseline vs challenger config.
Promotes challenger if statistically better via Wilcoxon signed-rank test.
"""

import json
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional
from scipy.stats import wilcoxon
import numpy as np

SHADOW_PATH = "strategy/shadow_results.json"


@dataclass
class ABPair:
    market_id: str
    baseline_pred: float
    challenger_pred: float
    actual_outcome: Optional[int] = None
    baseline_brier: Optional[float] = None
    challenger_brier: Optional[float] = None
    timestamp: str = ""

    def resolve(self, outcome: int):
        self.actual_outcome = outcome
        self.baseline_brier = (self.baseline_pred - outcome) ** 2
        self.challenger_brier = (self.challenger_pred - outcome) ** 2


class ShadowABTester:
    def __init__(self, baseline_version: str, challenger_version: str):
        self.baseline_version = baseline_version
        self.challenger_version = challenger_version
        self.pairs: list[ABPair] = []
        self._load()

    def _load(self):
        if os.path.exists(SHADOW_PATH):
            with open(SHADOW_PATH, "r") as f:
                data = json.load(f)
            if (data.get("baseline_version") == self.baseline_version
                    and data.get("challenger_version") == self.challenger_version):
                self.pairs = [ABPair(**p) for p in data.get("pairs", [])]

    def _save(self):
        os.makedirs(os.path.dirname(SHADOW_PATH), exist_ok=True)
        with open(SHADOW_PATH, "w") as f:
            json.dump({
                "baseline_version": self.baseline_version,
                "challenger_version": self.challenger_version,
                "pairs": [asdict(p) for p in self.pairs],
            }, f, indent=2)

    def record_prediction(self, market_id: str, baseline_pred: float, challenger_pred: float):
        """Record both configs' predictions for an upcoming market."""
        pair = ABPair(
            market_id=market_id,
            baseline_pred=baseline_pred,
            challenger_pred=challenger_pred,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self.pairs.append(pair)
        self._save()

    def resolve_market(self, market_id: str, outcome: int):
        """Resolve a market and compute Brier scores for both."""
        for pair in self.pairs:
            if pair.market_id == market_id and pair.actual_outcome is None:
                pair.resolve(outcome)
                self._save()
                return pair
        return None

    def get_resolved_pairs(self) -> list[ABPair]:
        return [p for p in self.pairs if p.actual_outcome is not None]

    def should_promote(self, min_samples: int = 10, alpha: float = 0.10) -> dict:
        """Decide whether to promote challenger over baseline.

        Uses Wilcoxon signed-rank test (non-parametric paired test).
        Promotes if challenger is significantly better at alpha level.
        """
        resolved = self.get_resolved_pairs()

        if len(resolved) < min_samples:
            return {
                "promote": False,
                "reason": f"insufficient samples: {len(resolved)}/{min_samples}",
                "n_resolved": len(resolved),
            }

        baseline_briers = [p.baseline_brier for p in resolved]
        challenger_briers = [p.challenger_brier for p in resolved]

        mean_base = float(np.mean(baseline_briers))
        mean_chall = float(np.mean(challenger_briers))

        # Challenger must have lower mean Brier
        if mean_chall >= mean_base:
            return {
                "promote": False,
                "reason": f"challenger not better: {mean_chall:.4f} >= {mean_base:.4f}",
                "baseline_brier": mean_base,
                "challenger_brier": mean_chall,
                "n_resolved": len(resolved),
            }

        # Wilcoxon signed-rank test (one-sided: baseline > challenger)
        try:
            stat, p_value = wilcoxon(
                baseline_briers, challenger_briers, alternative="greater"
            )
        except ValueError:
            # All differences are zero
            return {
                "promote": False,
                "reason": "no difference between configs",
                "n_resolved": len(resolved),
            }

        return {
            "promote": p_value < alpha,
            "p_value": round(float(p_value), 4),
            "baseline_brier": round(mean_base, 4),
            "challenger_brier": round(mean_chall, 4),
            "brier_improvement": round(mean_base - mean_chall, 4),
            "n_resolved": len(resolved),
            "reason": "significant improvement" if p_value < alpha else f"not significant: p={p_value:.3f}",
        }

    def summary(self) -> str:
        """Human-readable summary for demo/logging."""
        resolved = self.get_resolved_pairs()
        result = self.should_promote()
        lines = [
            f"Shadow A/B Test: v{self.baseline_version} vs v{self.challenger_version}",
            f"  Total pairs: {len(self.pairs)}, Resolved: {len(resolved)}",
        ]
        if result.get("baseline_brier"):
            lines.append(f"  Baseline Brier: {result['baseline_brier']:.4f}")
            lines.append(f"  Challenger Brier: {result['challenger_brier']:.4f}")
        if result.get("p_value"):
            lines.append(f"  p-value: {result['p_value']:.4f}")
        lines.append(f"  Decision: {'PROMOTE' if result['promote'] else 'HOLD'} — {result['reason']}")
        return "\n".join(lines)
