"""
Main Orchestrator: Ties together all components.
Runs the full pipeline: ingest -> predict -> log -> eval -> reflect -> update.
"""

import time
import schedule
import argparse
from datetime import datetime, timezone

from data.ingest import fetch_nws_observations, get_nws_forecast_high, fetch_daily_high
from data.regime_tagger import tag_regime_from_obs
from memory.episodic import get_connection, log_trade, get_trade_count
from memory.semantic import load_semantic, save_semantic
from memory.strategy_tree import StrategyTree
from eval.engine import run_eval, should_trigger_reflection
from reflection.loop import run_reflection
from reflection.writer import load_config, apply_reflection_to_config
from ab.shadow import ShadowABTester

import numpy as np


class TradingSkillOrchestrator:
    def __init__(self):
        self.conn = get_connection()
        self.semantic = load_semantic()
        self.config = load_config()
        self.tree = StrategyTree()
        self.trades_since_reflection = 0
        self.shadow_tester = None

    def predict(self, nws_forecast: float, regime: str, threshold: float) -> float:
        """Generate a prediction using current strategy config."""
        from scipy.stats import norm

        station = "KDEN"
        corrections = self.semantic.get("bias_corrections", {}).get(station, {})
        scalers = self.semantic.get("regime_confidence_scalers", {})

        bias_key = f"{regime}_adj_f"
        bias = corrections.get(bias_key, 0)
        scaler = scalers.get(regime, 1.0)

        adjusted = nws_forecast - bias * scaler
        diff = adjusted - threshold
        prob = float(norm.cdf(diff, loc=0, scale=2.5))
        return round(float(np.clip(prob, 0.02, 0.98)), 3)

    def run_daily_cycle(self):
        """Execute one daily prediction + evaluation cycle."""
        station = "DEN"
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        print(f"\n{'='*60}")
        print(f"Daily cycle: {today} | Strategy v{self.semantic['version']}")
        print(f"{'='*60}")

        # 1. Fetch current observations
        print("\n1. Fetching observations...")
        try:
            obs = fetch_nws_observations(station, hours=12)
            regime = tag_regime_from_obs(obs)
            print(f"   Regime: {regime}")
        except Exception as e:
            print(f"   Failed: {e}, defaulting to 'clear'")
            regime = "clear"

        # 2. Get NWS forecast
        print("2. Fetching NWS forecast...")
        try:
            nws_forecast = get_nws_forecast_high(station)
            print(f"   Forecast high: {nws_forecast}°F")
        except Exception as e:
            print(f"   Failed: {e}")
            return

        if nws_forecast is None:
            print("   No forecast available, skipping.")
            return

        # 3. Generate prediction
        threshold = round(nws_forecast)
        predicted_prob = self.predict(nws_forecast, regime, threshold)
        print(f"3. Prediction: P(high >= {threshold}°F) = {predicted_prob:.3f}")

        # 4. Check for yesterday's resolution
        print("4. Checking yesterday's resolution...")
        yesterday = (datetime.now(timezone.utc) - __import__('datetime').timedelta(days=1)).strftime("%Y-%m-%d")
        try:
            actual_high = fetch_daily_high(station, yesterday)
            if actual_high:
                print(f"   Yesterday actual high: {actual_high}°F")
                # Log the resolved trade (yesterday's prediction)
                # In production, you'd store yesterday's prediction and resolve it now
        except Exception as e:
            print(f"   Resolution check failed: {e}")

        # 5. Eval + reflection trigger check
        print("5. Running eval...")
        eval_report = run_eval(self.conn)
        if eval_report["n_trades"] > 0:
            print(f"   Overall Brier: {eval_report['overall_brier']}")
            print(f"   By regime: {eval_report['by_regime']}")

        should_reflect, reason = should_trigger_reflection(
            self.conn, eval_report, self.trades_since_reflection
        )

        if should_reflect:
            print(f"\n>>> REFLECTION TRIGGERED: {reason}")
            try:
                result = run_reflection(
                    self.conn, eval_report, self.semantic, self.tree
                )
                # Also apply to strategy config
                apply_reflection_to_config(self.config, result)
                self.config = load_config()
                self.semantic = load_semantic()
                self.trades_since_reflection = 0
            except Exception as e:
                print(f"   Reflection failed: {e}")
        else:
            print(f"   No reflection needed: {reason}")

    def run_scheduler(self):
        """Run the orchestrator on a schedule."""
        print("Starting Trading Skill Orchestrator...")
        print(f"Strategy version: {self.semantic['version']}")
        print(f"Total trades: {get_trade_count(self.conn)}")

        # Run daily at 6 AM UTC (midnight MDT for Denver)
        schedule.every().day.at("06:00").do(self.run_daily_cycle)

        # Run eval every 6 hours
        schedule.every(6).hours.do(lambda: print(f"Eval: {run_eval(self.conn).get('overall_brier', 'N/A')}"))

        print("\nScheduler running. Press Ctrl+C to stop.")
        while True:
            schedule.run_pending()
            time.sleep(60)


def main():
    parser = argparse.ArgumentParser(description="Trading Skill Orchestrator")
    parser.add_argument("--run-once", action="store_true", help="Run one cycle and exit")
    parser.add_argument("--schedule", action="store_true", help="Run on schedule")
    parser.add_argument("--eval", action="store_true", help="Run eval only")
    parser.add_argument("--reflect", action="store_true", help="Force a reflection cycle")
    args = parser.parse_args()

    orch = TradingSkillOrchestrator()

    if args.eval:
        report = run_eval(orch.conn)
        import json
        print(json.dumps(report, indent=2, default=str))
    elif args.reflect:
        report = run_eval(orch.conn)
        if report["n_trades"] > 0:
            run_reflection(orch.conn, report, orch.semantic, orch.tree)
        else:
            print("No trades to reflect on. Run backfill first.")
    elif args.run_once:
        orch.run_daily_cycle()
    elif args.schedule:
        orch.run_scheduler()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
