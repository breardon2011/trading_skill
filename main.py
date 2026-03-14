#!/usr/bin/env python3
"""
Self-Evolving Kalshi Climate Trading Agent.
Orchestrator loop that discovers profitable weather trading strategies
through iterative hypothesis testing with full audit trail.

Usage:
    python main.py --single-iteration
    python main.py --max-iterations 10
    python main.py --cities NYC CHI --max-iterations 50
"""

import os
import sys
import time
import hashlib
import shutil
import argparse
import subprocess
import traceback
from datetime import datetime, timezone, date, timedelta
from pathlib import Path

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent / ".env", override=True)

from config import (
    CITIES, STRATEGY_FILE, HEARTBEAT_FILE, RESULTS_DIR, PROJECT_DIR,
)
from data_explorer import build_historical_dataset, get_weather_data
from real_data_loader import build_backtest_dataset
from backtester import (
    load_strategy_module, run_walk_forward, evaluate_oos,
    save_backtest_results, ClimateBacktestMetrics,
)
from pitfall_detector import detect_pitfalls, format_pitfall_report
from research_journal import (
    init_journal, init_experiment_log, get_next_exp_num,
    get_best_oos_sharpe, get_recent_experiments, get_experiment_history,
    log_experiment, log_hypothesis, get_summary_stats,
    log_phase_transition, log_evolution_summary,
)
from idea_engine import (
    generate_hypotheses, modify_strategy, decide_phase,
    load_discoveries, save_discoveries, reflect_on_results,
)


def strategy_hash() -> str:
    """SHA256 of current strategy.py, first 12 chars."""
    return hashlib.sha256(STRATEGY_FILE.read_bytes()).hexdigest()[:12]


def snapshot_strategy(exp_num: int) -> Path:
    """Save strategy.py copy to results/exp_NNNN/."""
    exp_dir = RESULTS_DIR / f"exp_{exp_num:04d}"
    exp_dir.mkdir(parents=True, exist_ok=True)
    dest = exp_dir / "strategy_snapshot.py"
    shutil.copy2(STRATEGY_FILE, dest)
    return dest


def git_commit_strategy(message: str):
    """Commit strategy.py and journal."""
    repo_root = str(PROJECT_DIR)
    subprocess.run(
        ["git", "add", str(STRATEGY_FILE), str(PROJECT_DIR / "JOURNAL.md"),
         str(PROJECT_DIR / "experiment_log.tsv")],
        cwd=repo_root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo_root, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def git_revert_strategy():
    """Revert strategy.py to last committed version."""
    subprocess.run(
        ["git", "checkout", "--", str(STRATEGY_FILE)],
        cwd=str(PROJECT_DIR), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )


def write_heartbeat(exp_num: int, best_sharpe: float, phase: str,
                     total_passed: int, total_committed: int,
                     start_time: datetime, last_notes: str):
    """Write HEARTBEAT.md status file."""
    uptime = datetime.now(timezone.utc) - start_time
    hours = int(uptime.total_seconds() // 3600)
    minutes = int((uptime.total_seconds() % 3600) // 60)

    stats = get_summary_stats()

    md = f"""# Climate Trading Agent Heartbeat

**Last Updated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC
**Status:** RUNNING
**Experiment:** #{exp_num}
**Phase:** {phase}
**Uptime:** {hours}h {minutes}m

## Performance
| Metric | Value |
|--------|-------|
| Experiments run | {stats.get('total', 0)} |
| Passed | {stats.get('passed', 0)} |
| Committed (improved) | {stats.get('committed', 0)} |
| Pass rate | {stats.get('pass_rate', 0):.0%} |
| Best OOS Sharpe | {best_sharpe:.3f} |

## Last Action
{last_notes}
"""
    HEARTBEAT_FILE.write_text(md)


def load_historical_data(cities: list, lookback_days: int = 365) -> dict:
    """Load real Kalshi climate market data for all target cities."""
    city_data = {}
    for city in cities:
        print(f"  Loading real market data for {city}...")
        records = build_backtest_dataset(city, "tmax")
        if records:
            # Optionally limit to recent data
            if lookback_days and len(records) > lookback_days:
                records = records[-lookback_days:]
            city_data[city] = records
            print(f"    {len(records)} trading days ({records[0]['date']} to {records[-1]['date']})")
        else:
            print(f"    WARNING: No real data for {city}, trying Open-Meteo fallback...")
            end = date.today() - timedelta(days=1)
            start = end - timedelta(days=lookback_days)
            fallback = build_historical_dataset(city, start.isoformat(), end.isoformat())
            if fallback:
                for r in fallback:
                    r["city"] = city
                city_data[city] = fallback
                print(f"    Fallback: {len(fallback)} days")
    return city_data


def run_single_iteration(
    exp_num: int,
    city_data: dict,
    hypothesis: dict,
    phase_info: dict,
    best_oos_sharpe: float,
    all_hypotheses: list = None,
) -> dict:
    """
    Run one full iteration: modify strategy, backtest, evaluate, log.

    Returns dict with results.
    """
    phase = phase_info.get("phase", "explore")

    # 1. Read current strategy
    current_strategy = STRATEGY_FILE.read_text()
    current_hash = strategy_hash()

    # 2. Modify strategy based on hypothesis
    print(f"  Hypothesis: {hypothesis.get('title', 'unnamed')}")
    recent = get_recent_experiments(15)

    new_strategy = modify_strategy(current_strategy, hypothesis, recent, phase)

    if new_strategy is None:
        print("  No modification generated. Skipping.")
        return {"skipped": True}

    new_hash = hashlib.sha256(new_strategy.encode()).hexdigest()[:12]
    if new_hash == current_hash:
        print("  Strategy unchanged. Skipping.")
        return {"skipped": True}

    # 3. Write new strategy and snapshot
    STRATEGY_FILE.write_text(new_strategy)
    s_hash = strategy_hash()
    snapshot_strategy(exp_num)
    print(f"  Strategy modified (hash: {s_hash})")

    # 3b. Quick smoke test: does the strategy generate ANY trades?
    try:
        import numpy as np
        test_module = load_strategy_module()
        sample_city = list(city_data.keys())[0]
        sample_records = city_data[sample_city][:10]

        # If strategy has train(), smoke-test training first
        if hasattr(test_module, "train"):
            from backtester import train_strategy
            np.random.seed(42)
            success, err = train_strategy(test_module, sample_records, sample_city, {})
            if not success:
                print(f"  Smoke test: train() failed: {err}")
                git_revert_strategy()
                return {"skipped": True, "reason": f"train() failed: {err}"}
            print(f"  Smoke test: train() OK on {len(sample_records)} records")

        trade_count = 0
        for day in sample_records:
            actual_h = day.get("actual_high", 70) or 70
            month = int(day["date"][5:7])
            from backtester import _synthetic_market_prices, _get_approx_normals
            weather = {
                "forecast_high": actual_h + np.random.normal(0, 3),
                "forecast_low": (day.get("actual_low", 50) or 50) + np.random.normal(0, 3),
                "precipitation": day.get("precipitation"),
                "max_wind": day.get("max_wind"),
                "month": month,
                "climate_normals": _get_approx_normals(sample_city, month),
            }
            markets = day.get("markets") or _synthetic_market_prices(day)
            preds = test_module.predict(sample_city, day["date"], weather, markets)
            trade_count += len(preds)
        if trade_count == 0:
            print(f"  Smoke test: 0 trades in 10 sample days. Strategy too restrictive.")
            git_revert_strategy()
            return {"skipped": True, "reason": "0 trades in smoke test"}
        else:
            print(f"  Smoke test: {trade_count} trades in 10 days - OK")
    except Exception as e:
        print(f"  Smoke test error: {e}. Proceeding anyway.")

    # 4. Run walk-forward backtest on each city
    all_results = {}
    best_city_sharpe = -999
    best_city = None
    all_passed = True

    for city, records in city_data.items():
        try:
            strategy_module = load_strategy_module()
            is_metrics, oos_metrics = run_walk_forward(
                strategy_module, records, market_history={},
            )

            passed, reasons = evaluate_oos(oos_metrics)

            # Pitfall detection
            is_clean, pitfalls = detect_pitfalls(
                is_metrics, oos_metrics,
                experiment_history=get_experiment_history(),
                strategy_code=new_strategy,
            )
            if not is_clean:
                passed = False

            all_results[city] = {
                "is": is_metrics.to_dict(),
                "oos": oos_metrics.to_dict(),
                "passed": passed,
                "reasons": reasons,
                "pitfalls": pitfalls,
                "is_metrics": is_metrics,
                "oos_metrics": oos_metrics,
            }

            status = "PASS" if passed else "FAIL"
            print(
                f"  {city}: {status} | "
                f"IS: acc={is_metrics.accuracy:.1%} sharpe={is_metrics.sharpe_ratio:.3f} | "
                f"OOS: acc={oos_metrics.accuracy:.1%} sharpe={oos_metrics.sharpe_ratio:.3f} pnl=${oos_metrics.total_pnl:.2f}"
            )
            if reasons:
                print(f"    Rejections: {', '.join(reasons[:3])}")
            if pitfalls:
                critical = [p for p in pitfalls if p["severity"] == "critical"]
                if critical:
                    print(f"    Pitfalls: {', '.join(p['type'] for p in critical)}")

            if not passed:
                all_passed = False

            if passed and oos_metrics.sharpe_ratio > best_city_sharpe:
                best_city_sharpe = oos_metrics.sharpe_ratio
                best_city = city

            # Log to TSV
            log_experiment(
                exp_num, city, s_hash,
                is_metrics, oos_metrics,
                passed=passed, committed=False,
                pitfalls=pitfalls,
                notes=hypothesis.get("title", ""),
            )

        except Exception as e:
            print(f"  {city}: ERROR - {e}")
            traceback.print_exc()
            all_passed = False

    # 5. LLM Reflection: post-trade analysis
    reflection = {}
    if all_results:
        print("  Reflecting on results...")
        recent = get_recent_experiments(15)
        reflection = reflect_on_results(
            hypothesis, new_strategy, all_results, recent, phase,
        )
        key_insight = reflection.get('key_insight', 'N/A')
        if isinstance(key_insight, list):
            key_insight = '; '.join(str(x) for x in key_insight)
        print(f"  Reflection key insight: {str(key_insight)[:120]}")
        suggestions = reflection.get("suggestions", "")
        if suggestions:
            if isinstance(suggestions, list):
                suggestions = '; '.join(str(x) for x in suggestions)
            print(f"  Suggestion: {str(suggestions)[:120]}")

    # 6. Log hypothesis to journal with full context
    if all_results:
        # Use first city's metrics for journal (or best city)
        ref_city = best_city or list(all_results.keys())[0]
        ref = all_results[ref_city]
        log_hypothesis(
            exp_num, hypothesis,
            ref["is_metrics"], ref["oos_metrics"],
            all_passed, ref["pitfalls"], committed=False,
            phase_info=phase_info,
            all_hypotheses=all_hypotheses,
            all_city_results=all_results,
            reflection=reflection,
        )

    # 7. Save detailed results
    save_backtest_results(exp_num, {
        "experiment": exp_num,
        "hypothesis": hypothesis.get("title", ""),
        "phase": phase,
        "strategy_hash": s_hash,
        "reflection": reflection,
        "results": {c: {k: v for k, v in r.items() if k not in ("is_metrics", "oos_metrics")}
                    for c, r in all_results.items()},
    })

    return {
        "all_passed": all_passed,
        "best_city_sharpe": best_city_sharpe,
        "best_city": best_city,
        "strategy_hash": s_hash,
        "all_results": all_results,
    }


def main():
    parser = argparse.ArgumentParser(description="Self-Evolving Climate Trading Agent")
    parser.add_argument("--cities", nargs="+", default=["NYC", "CHI"],
                        help="City codes to trade (default: NYC CHI)")
    parser.add_argument("--max-iterations", type=int, default=0,
                        help="Max iterations (0 = infinite)")
    parser.add_argument("--single-iteration", action="store_true",
                        help="Run exactly one iteration then exit")
    parser.add_argument("--lookback-days", type=int, default=365,
                        help="Days of historical data (default: 365)")
    parser.add_argument("--sleep", type=int, default=3,
                        help="Seconds between iterations")
    parser.add_argument("--dry-run", action="store_true",
                        help="Run without Claude API (fallback hypotheses)")
    args = parser.parse_args()

    if args.single_iteration:
        args.max_iterations = 1

    print("=" * 60)
    print("SELF-EVOLVING CLIMATE TRADING AGENT")
    print("=" * 60)
    print(f"Cities: {args.cities}")
    print(f"Max iterations: {args.max_iterations or 'infinite'}")
    print(f"Lookback: {args.lookback_days} days")
    print()

    # Validate cities
    for city in args.cities:
        if city not in CITIES:
            print(f"ERROR: Unknown city '{city}'. Available: {list(CITIES.keys())}")
            sys.exit(1)

    # Initialize
    init_journal()
    init_experiment_log()

    # Load historical data
    print("Loading historical weather data...")
    city_data = load_historical_data(args.cities, args.lookback_days)
    if not city_data:
        print("ERROR: No historical data loaded. Check network connection.")
        sys.exit(1)
    print()

    # State
    start_time = datetime.now(timezone.utc)
    exp_num = get_next_exp_num()
    best_oos_sharpe = get_best_oos_sharpe()
    total_passed = 0
    total_committed = 0
    consecutive_failures = 0
    consecutive_improvements = 0
    iteration = 0

    available_data_sources = ["nws_forecast", "open_meteo_forecast", "climate_normals",
                               "nws_observations", "nws_alerts"]
    prev_phase = None

    print(f"Starting from experiment #{exp_num}, best OOS Sharpe: {best_oos_sharpe:.3f}")
    print("=" * 60)

    while True:
        iteration += 1
        iter_start = time.time()

        if args.max_iterations and iteration > args.max_iterations:
            print(f"\nMax iterations ({args.max_iterations}) reached. Stopping.")
            break

        print(f"\n{'='*60}")
        print(f"--- Iteration {iteration} | Experiment #{exp_num} ---")

        # 1. Decide research phase
        recent = get_recent_experiments(20)
        phase_info = decide_phase(
            experiment_count=exp_num - 1,
            experiment_history=recent,
            consecutive_failures=consecutive_failures,
            consecutive_improvements=consecutive_improvements,
            best_sharpe=best_oos_sharpe,
        )
        phase = phase_info.get("phase", "explore")
        print(f"  Phase: {phase} | {phase_info.get('directive', '')[:80]}")

        # Log phase transitions
        if prev_phase and phase != prev_phase:
            print(f"  >>> PHASE SHIFT: {prev_phase} -> {phase}")
            log_phase_transition(prev_phase, phase, phase_info.get("reasoning", ""))
        prev_phase = phase

        # 2. Generate hypotheses
        current_strategy = STRATEGY_FILE.read_text()
        hypotheses = generate_hypotheses(
            experiment_history=recent,
            current_strategy=current_strategy,
            available_data_sources=available_data_sources,
            best_sharpe=best_oos_sharpe,
            phase=phase,
        )
        print(f"  Generated {len(hypotheses)} hypotheses")
        for h in hypotheses:
            print(f"    - {h.get('title', '?')}")

        # 3. Test top hypothesis
        hypothesis = hypotheses[0] if hypotheses else {
            "title": "Parameter tweak",
            "rationale": "Adjust thresholds",
            "data_sources": [],
            "implementation_sketch": "Tweak edge threshold",
        }

        result = run_single_iteration(
            exp_num, city_data, hypothesis, phase_info, best_oos_sharpe,
            all_hypotheses=hypotheses,
        )

        if result.get("skipped"):
            print("  Skipped — trying next hypothesis...")
            if len(hypotheses) > 1:
                result = run_single_iteration(
                    exp_num, city_data, hypotheses[1], phase_info, best_oos_sharpe,
                    all_hypotheses=hypotheses,
                )
            if result.get("skipped"):
                consecutive_failures += 1
                time.sleep(args.sleep)
                continue

        # 4. Git ratchet
        committed = False
        best_city_sharpe = result.get("best_city_sharpe", -999)

        if result.get("all_passed") and best_city_sharpe > best_oos_sharpe:
            msg = (
                f"climate exp_{exp_num:04d}: "
                f"OOS Sharpe {best_city_sharpe:.3f} on {result.get('best_city', '?')} "
                f"(prev: {best_oos_sharpe:.3f}) | {hypothesis.get('title', '')}"
            )
            git_commit_strategy(msg)
            best_oos_sharpe = best_city_sharpe
            committed = True
            total_committed += 1
            consecutive_failures = 0
            consecutive_improvements += 1
            print(f"  COMMITTED: new best Sharpe {best_oos_sharpe:.3f}")
        else:
            git_revert_strategy()
            consecutive_failures += 1
            consecutive_improvements = 0
            print(f"  REVERTED: no improvement (best: {best_oos_sharpe:.3f}, failures: {consecutive_failures})")

        if result.get("all_passed"):
            total_passed += 1

        # 5. Heartbeat
        write_heartbeat(
            exp_num + 1, best_oos_sharpe, phase,
            total_passed, total_committed, start_time,
            f"Exp #{exp_num}: {'COMMITTED' if committed else 'reverted'} | "
            f"Hypothesis: {hypothesis.get('title', '?')} | Phase: {phase}",
        )

        # Log evolution summary every 5 experiments
        if exp_num % 5 == 0:
            log_evolution_summary()

        elapsed = time.time() - iter_start
        print(f"  Duration: {elapsed:.1f}s")

        exp_num += 1
        time.sleep(args.sleep)

    # Final evolution summary
    log_evolution_summary()

    # Final summary
    stats = get_summary_stats()
    print(f"\n{'='*60}")
    print("AGENT COMPLETE")
    print(f"Total experiments: {stats.get('total', 0)}")
    print(f"Passed: {stats.get('passed', 0)}")
    print(f"Committed: {stats.get('committed', 0)}")
    print(f"Best OOS Sharpe: {best_oos_sharpe:.3f}")
    print("=" * 60)


if __name__ == "__main__":
    main()
