"""Background evolution runner. Wraps main.py logic in a thread."""

import sys
import os
import time
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env", override=True)

from api.state import evolution_state

from config import STRATEGY_FILE
from research_journal import (
    init_journal, init_experiment_log, get_next_exp_num,
    get_best_oos_sharpe, get_recent_experiments, get_experiment_history,
    log_phase_transition, log_evolution_summary,
)
from idea_engine import generate_hypotheses, decide_phase


def run_evolution(task_id: str, cities: list[str], max_iterations: int, lookback_days: int):
    """Run the evolution loop in a background thread.
    Reuses run_single_iteration from main.py directly.
    """
    # Import here to avoid circular imports and ensure .env is loaded
    from main import (
        run_single_iteration, load_historical_data,
        git_commit_strategy, git_revert_strategy, write_heartbeat,
        strategy_hash,
    )

    state = evolution_state

    if not state.lock.acquire(blocking=False):
        raise RuntimeError("Evolution already running")

    try:
        state.reset(task_id, max_iterations)

        # Load data
        state.phase = "loading_data"
        city_data = load_historical_data(cities, lookback_days)
        if not city_data:
            state.status = "failed"
            state.error = "No historical data loaded"
            return

        init_journal()
        init_experiment_log()

        exp_num = get_next_exp_num()
        best_oos_sharpe = get_best_oos_sharpe()
        state.best_sharpe = best_oos_sharpe
        state.current_experiment = exp_num

        consecutive_failures = 0
        consecutive_improvements = 0
        start_time = datetime.now(timezone.utc)
        prev_phase = None

        for iteration in range(1, max_iterations + 1):
            if state.cancel_requested:
                state.status = "cancelled"
                return

            state.current_iteration = iteration
            state.current_experiment = exp_num

            # Decide phase
            recent = get_recent_experiments(20)
            phase_info = decide_phase(
                experiment_count=exp_num - 1,
                experiment_history=recent,
                consecutive_failures=consecutive_failures,
                consecutive_improvements=consecutive_improvements,
                best_sharpe=best_oos_sharpe,
            )
            phase = phase_info.get("phase", "explore")
            state.phase = phase

            if prev_phase and phase != prev_phase:
                log_phase_transition(prev_phase, phase, phase_info.get("reasoning", ""))
            prev_phase = phase

            # Generate hypotheses
            current_strategy = STRATEGY_FILE.read_text()
            hypotheses = generate_hypotheses(
                experiment_history=recent,
                current_strategy=current_strategy,
                available_data_sources=["nws_forecast", "open_meteo_forecast",
                                        "climate_normals", "nws_observations"],
                best_sharpe=best_oos_sharpe,
                phase=phase,
            )

            hypothesis = hypotheses[0] if hypotheses else {
                "title": "Parameter tweak",
                "rationale": "Adjust thresholds",
                "data_sources": [],
                "implementation_sketch": "Tweak edge threshold",
            }
            state.last_hypothesis = hypothesis.get("title", "?")

            # Run iteration
            result = run_single_iteration(
                exp_num, city_data, hypothesis, phase_info, best_oos_sharpe,
                all_hypotheses=hypotheses,
            )

            if result.get("skipped") and len(hypotheses) > 1:
                result = run_single_iteration(
                    exp_num, city_data, hypotheses[1], phase_info, best_oos_sharpe,
                    all_hypotheses=hypotheses,
                )

            # Git ratchet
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
                state.best_sharpe = best_oos_sharpe
                committed = True
                consecutive_failures = 0
                consecutive_improvements += 1
                state.last_result = "COMMITTED"
            elif not result.get("skipped"):
                git_revert_strategy()
                consecutive_failures += 1
                consecutive_improvements = 0
                state.last_result = "REVERTED"
            else:
                consecutive_failures += 1
                state.last_result = "SKIPPED"

            # Log iteration
            iter_log = {
                "iteration": iteration,
                "experiment": exp_num,
                "hypothesis": hypothesis.get("title", "?"),
                "phase": phase,
                "result": state.last_result,
                "best_sharpe": best_oos_sharpe,
                "best_city_sharpe": best_city_sharpe,
                "best_city": result.get("best_city"),
            }
            state.iterations_log.append(iter_log)

            # Heartbeat
            write_heartbeat(
                exp_num + 1, best_oos_sharpe, phase,
                0, 0, start_time,
                f"Exp #{exp_num}: {state.last_result} | {hypothesis.get('title', '?')}",
            )

            if exp_num % 5 == 0:
                log_evolution_summary()

            exp_num += 1

        # Complete
        log_evolution_summary()
        state.status = "completed"

    except Exception as e:
        state.status = "failed"
        state.error = f"{type(e).__name__}: {str(e)}\n{traceback.format_exc()}"
    finally:
        state.lock.release()


def start_evolution_thread(task_id: str, cities: list[str],
                           max_iterations: int, lookback_days: int) -> bool:
    """Start evolution in a background thread. Returns False if already running."""
    if evolution_state.lock.locked():
        return False

    t = threading.Thread(
        target=run_evolution,
        args=(task_id, cities, max_iterations, lookback_days),
        daemon=True,
    )
    t.start()
    return True
