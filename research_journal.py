"""
Persistent Research Audit Trail.
Tracks every hypothesis tested with full metrics and pitfall flags.
"""

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from config import JOURNAL_FILE, EXPERIMENT_LOG
from backtester import ClimateBacktestMetrics


LOG_HEADER = (
    "exp_id\ttimestamp\tstrategy_hash\tcity\t"
    "is_accuracy\tis_sharpe\tis_trades\t"
    "oos_accuracy\toos_sharpe\toos_trades\toos_edge\toos_pnl\toos_brier\t"
    "passed\tcommitted\tpitfalls\tnotes"
)


def init_journal():
    """Create JOURNAL.md if it doesn't exist."""
    if not JOURNAL_FILE.exists():
        JOURNAL_FILE.write_text(
            "# Climate Trading Research Journal\n\n"
            "Auto-generated audit trail of hypotheses tested by the self-evolving agent.\n\n"
            "---\n\n"
        )


def init_experiment_log():
    """Create experiment_log.tsv if it doesn't exist."""
    if not EXPERIMENT_LOG.exists():
        EXPERIMENT_LOG.write_text(LOG_HEADER + "\n")


def get_next_exp_num() -> int:
    """Get next experiment number from log."""
    if not EXPERIMENT_LOG.exists():
        return 1
    lines = EXPERIMENT_LOG.read_text().strip().split("\n")
    if len(lines) <= 1:
        return 1
    try:
        return int(lines[-1].split("\t")[0]) + 1
    except (ValueError, IndexError):
        return 1


def get_best_oos_sharpe() -> float:
    """Get best OOS Sharpe from committed experiments."""
    if not EXPERIMENT_LOG.exists():
        return -999.0
    lines = EXPERIMENT_LOG.read_text().strip().split("\n")
    best = -999.0
    for line in lines[1:]:
        parts = line.split("\t")
        try:
            committed = parts[14].strip().lower() == "true"
            if committed:
                sharpe = float(parts[8])
                best = max(best, sharpe)
        except (IndexError, ValueError):
            continue
    return best


def get_recent_experiments(n: int = 20) -> str:
    """Get last N experiments as formatted text."""
    if not EXPERIMENT_LOG.exists():
        return "No experiments yet."
    lines = EXPERIMENT_LOG.read_text().strip().split("\n")
    if len(lines) <= 1:
        return "No experiments yet."
    header = lines[0]
    recent = lines[-n:] if len(lines) > n + 1 else lines[1:]
    return header + "\n" + "\n".join(recent)


def get_experiment_history() -> List[Dict]:
    """Parse experiment log into list of dicts."""
    if not EXPERIMENT_LOG.exists():
        return []
    lines = EXPERIMENT_LOG.read_text().strip().split("\n")
    if len(lines) <= 1:
        return []
    headers = lines[0].split("\t")
    experiments = []
    for line in lines[1:]:
        parts = line.split("\t")
        exp = {}
        for i, h in enumerate(headers):
            exp[h] = parts[i] if i < len(parts) else ""
        experiments.append(exp)
    return experiments


def log_experiment(
    exp_num: int,
    city: str,
    strategy_hash: str,
    is_metrics: ClimateBacktestMetrics,
    oos_metrics: ClimateBacktestMetrics,
    passed: bool,
    committed: bool,
    pitfalls: List[Dict],
    notes: str = "",
):
    """Append one row to experiment_log.tsv."""
    init_experiment_log()

    pitfall_summary = "; ".join(
        f"{p['type']}({p['severity']})" for p in pitfalls
    ) if pitfalls else "clean"

    row = (
        f"{exp_num}\t{datetime.now(timezone.utc).isoformat()}\t{strategy_hash}\t{city}\t"
        f"{is_metrics.accuracy}\t{is_metrics.sharpe_ratio}\t{is_metrics.total_trades}\t"
        f"{oos_metrics.accuracy}\t{oos_metrics.sharpe_ratio}\t{oos_metrics.total_trades}\t"
        f"{oos_metrics.edge_pct}\t{oos_metrics.total_pnl}\t{oos_metrics.brier_score}\t"
        f"{passed}\t{committed}\t{pitfall_summary}\t{notes}"
    )
    with open(EXPERIMENT_LOG, "a") as f:
        f.write(row + "\n")


def log_hypothesis(
    exp_num: int,
    hypothesis: Dict,
    is_metrics: ClimateBacktestMetrics,
    oos_metrics: ClimateBacktestMetrics,
    passed: bool,
    pitfalls: List[Dict],
    committed: bool,
    phase_info: Optional[Dict] = None,
    all_hypotheses: Optional[List[Dict]] = None,
    all_city_results: Optional[Dict] = None,
    reflection: Optional[Dict] = None,
):
    """Log a hypothesis test to JOURNAL.md with full thinking/evolution details."""
    init_journal()

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    title = hypothesis.get("title", f"Experiment #{exp_num}")
    rationale = hypothesis.get("rationale", "")
    sketch = hypothesis.get("implementation_sketch", "")
    expected_edge = hypothesis.get("expected_edge", "")
    risk = hypothesis.get("risk", "")
    data_sources = hypothesis.get("data_sources", [])

    if committed:
        verdict = "PASS + COMMITTED"
        verdict_emoji = "[*]"
    elif passed:
        verdict = "PASS"
        verdict_emoji = "[+]"
    else:
        verdict = "FAIL"
        verdict_emoji = "[-]"

    # Phase thinking
    phase_text = ""
    if phase_info:
        phase = phase_info.get("phase", "?")
        reasoning = phase_info.get("reasoning", "")
        directive = phase_info.get("directive", "")
        phase_text = f"""### Agent Thinking
**Phase:** {phase.upper()}
**Why:** {reasoning}
**Directive:** {directive}
"""

    # All hypotheses considered
    hyp_text = ""
    if all_hypotheses and len(all_hypotheses) > 1:
        hyp_text = "### Hypotheses Considered\n"
        for i, h in enumerate(all_hypotheses):
            marker = ">>> SELECTED" if i == 0 else ""
            hyp_text += f"{i+1}. **{h.get('title', '?')}** {marker}\n"
            if h.get('rationale'):
                hyp_text += f"   {h['rationale'][:120]}\n"
        hyp_text += "\n"

    # Per-city results
    city_text = ""
    if all_city_results:
        city_text = "### Results by City\n"
        for city, r in all_city_results.items():
            oos = r.get("oos_metrics") or r.get("oos", {})
            if hasattr(oos, 'sharpe_ratio'):
                city_text += (
                    f"- **{city}**: OOS Sharpe={oos.sharpe_ratio:.3f} "
                    f"P&L=${oos.total_pnl:.2f} "
                    f"Acc={oos.accuracy:.1%} "
                    f"Trades={oos.total_trades}\n"
                )
            elif isinstance(oos, dict):
                city_text += (
                    f"- **{city}**: OOS Sharpe={oos.get('sharpe_ratio', 0):.3f} "
                    f"P&L=${oos.get('total_pnl', 0):.2f} "
                    f"Acc={oos.get('accuracy', 0):.1%} "
                    f"Trades={oos.get('total_trades', 0)}\n"
                )
        city_text += "\n"

    # Pitfalls
    pitfall_text = ""
    if pitfalls:
        pitfall_text = "### Pitfall Flags\n"
        for p in pitfalls:
            icon = "[!!!]" if p["severity"] == "critical" else "[!]"
            pitfall_text += f"- {icon} **{p['type']}**: {p['message']}\n"
        pitfall_text += "\n"

    # Reflection (LLM post-trade analysis)
    reflection_text = ""
    if reflection and reflection.get("diagnosis"):
        reflection_text = f"""### Agent Reflection
**Diagnosis:** {reflection.get('diagnosis', 'N/A')}
**Patterns:** {reflection.get('patterns', 'N/A')}
**Suggestions:** {reflection.get('suggestions', 'N/A')}
**Key Insight:** {reflection.get('key_insight', 'N/A')}
**Confidence:** {reflection.get('confidence', 0):.0%}

"""

    # Evolution metric tracking
    stats = get_summary_stats()
    evolution_text = f"""### Evolution Tracker
| Metric | This Exp | Running Best | Trend |
|--------|----------|-------------|-------|
| OOS Sharpe | {oos_metrics.sharpe_ratio:.3f} | {stats.get('best_sharpe', 0):.3f} | {'UP' if oos_metrics.sharpe_ratio > stats.get('avg_sharpe', 0) else 'DOWN'} |
| OOS P&L | ${oos_metrics.total_pnl:.2f} | - | - |
| Accuracy | {oos_metrics.accuracy:.1%} | - | - |
| Edge | {oos_metrics.edge_pct:.1f}% | - | - |
| Experiments | {stats.get('total', 0)+1} | Pass rate: {stats.get('pass_rate', 0):.0%} | - |
"""

    entry = f"""
## {verdict_emoji} Exp #{exp_num}: {title}
**Date:** {timestamp} | **Verdict:** {verdict}

**Hypothesis:** {rationale}
{f"**Implementation:** {sketch}" if sketch else ""}
{f"**Expected Edge:** {expected_edge}" if expected_edge else ""}
{f"**Risk:** {risk}" if risk else ""}
**Data Sources:** {', '.join(data_sources) if data_sources else 'standard'}

{phase_text}{hyp_text}{city_text}### Aggregate Results
| Metric | In-Sample | Out-of-Sample |
|--------|-----------|---------------|
| Sharpe | {is_metrics.sharpe_ratio:.3f} | {oos_metrics.sharpe_ratio:.3f} |
| P&L | ${is_metrics.total_pnl:.2f} | ${oos_metrics.total_pnl:.2f} |
| Accuracy | {is_metrics.accuracy:.1%} | {oos_metrics.accuracy:.1%} |
| Trades | {is_metrics.total_trades} | {oos_metrics.total_trades} |
| Edge | {is_metrics.edge_pct:.1f}% | {oos_metrics.edge_pct:.1f}% |
| Brier | {is_metrics.brier_score:.3f} | {oos_metrics.brier_score:.3f} |

{pitfall_text}{reflection_text}{evolution_text}
---
"""
    with open(JOURNAL_FILE, "a") as f:
        f.write(entry)


def log_phase_transition(old_phase: str, new_phase: str, reasoning: str):
    """Log when the agent changes research phase."""
    init_journal()
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    entry = f"""
> **[PHASE SHIFT]** {timestamp}: {old_phase.upper()} -> {new_phase.upper()}
> {reasoning}

"""
    with open(JOURNAL_FILE, "a") as f:
        f.write(entry)


def log_evolution_summary():
    """Append a summary of metric evolution to the journal."""
    experiments = get_experiment_history()
    if len(experiments) < 2:
        return

    init_journal()

    # Track metric progression
    sharpes = []
    pnls = []
    accuracies = []
    for e in experiments:
        try:
            sharpes.append(float(e.get("oos_sharpe", 0)))
        except ValueError:
            sharpes.append(0)
        try:
            pnls.append(float(e.get("oos_pnl", 0)))
        except ValueError:
            pnls.append(0)
        try:
            accuracies.append(float(e.get("oos_accuracy", 0)))
        except ValueError:
            accuracies.append(0)

    n = len(sharpes)
    first_half = sharpes[:n//2]
    second_half = sharpes[n//2:]

    avg_first = sum(first_half) / max(len(first_half), 1)
    avg_second = sum(second_half) / max(len(second_half), 1)

    entry = f"""
### Metric Evolution (after {n} experiments)
- **OOS Sharpe trend**: first half avg={avg_first:.3f}, second half avg={avg_second:.3f} {'IMPROVING' if avg_second > avg_first else 'DECLINING'}
- **Best OOS Sharpe**: {max(sharpes):.3f} (exp #{sharpes.index(max(sharpes))+1})
- **Best OOS P&L**: ${max(pnls):.2f}
- **Sharpe progression**: {' -> '.join(f'{s:.2f}' for s in sharpes[-5:])}

"""
    with open(JOURNAL_FILE, "a") as f:
        f.write(entry)


def get_summary_stats() -> Dict:
    """Compute summary statistics from experiment log."""
    experiments = get_experiment_history()
    if not experiments:
        return {"total": 0}

    total = len(experiments)
    passed = sum(1 for e in experiments if e.get("passed", "").lower() == "true")
    committed = sum(1 for e in experiments if e.get("committed", "").lower() == "true")

    sharpes = []
    for e in experiments:
        try:
            sharpes.append(float(e.get("oos_sharpe", 0)))
        except ValueError:
            pass

    return {
        "total": total,
        "passed": passed,
        "committed": committed,
        "pass_rate": passed / max(total, 1),
        "best_sharpe": max(sharpes) if sharpes else 0,
        "avg_sharpe": sum(sharpes) / len(sharpes) if sharpes else 0,
    }
