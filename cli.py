#!/usr/bin/env python3
"""CLI client for the Climate Trading Agent API."""

import argparse
import json
import sys
import time
import requests

DEFAULT_BASE = "http://localhost:8000"


def api(method, path, base=DEFAULT_BASE, **kwargs):
    """Make an API call and return parsed JSON."""
    url = f"{base}{path}"
    try:
        resp = getattr(requests, method)(url, timeout=30, **kwargs)
        if resp.status_code >= 400:
            detail = resp.json().get("detail", resp.text) if resp.headers.get("content-type", "").startswith("application/json") else resp.text
            print(f"Error {resp.status_code}: {detail}", file=sys.stderr)
            sys.exit(1)
        return resp.json()
    except requests.ConnectionError:
        print(f"Cannot connect to {base}. Is the API running? Start it with: python3 run_api.py", file=sys.stderr)
        sys.exit(1)


def cmd_status(args):
    """Show agent status."""
    s = api("get", "/status", args.base)
    print(f"{'='*50}")
    print(f"  Agent Status")
    print(f"{'='*50}")
    print(f"  Running:      {'YES' if s['is_running'] else 'no'}")
    if s.get("current_task_id"):
        print(f"  Task ID:      {s['current_task_id']}")
    if s.get("phase"):
        print(f"  Phase:        {s['phase']}")
    print(f"  Best Sharpe:  {s['best_sharpe']:.3f}")
    print(f"  Experiments:  {s['experiment_count']}")
    print(f"  Passed:       {s['passed']} ({s['pass_rate']:.0%})")
    print(f"  Committed:    {s['committed']}")
    if s.get("strategy_hash"):
        print(f"  Strategy:     {s['strategy_hash']}")
    print(f"{'='*50}")


def cmd_evolve(args):
    """Start an evolution run and optionally follow progress."""
    body = {
        "cities": args.cities,
        "max_iterations": args.iterations,
        "lookback_days": args.lookback,
    }
    result = api("post", "/evolve", args.base, json=body)
    task_id = result["task_id"]
    print(f"Evolution started: task_id={task_id}")

    if not args.follow:
        print(f"Poll status:  cli.py poll {task_id}")
        print(f"Cancel:       cli.py cancel {task_id}")
        return

    # Follow mode — poll until done
    print(f"Following progress (Ctrl+C to detach)...\n")
    last_iter = 0
    last_phase = ""
    poll_errors = 0
    try:
        while True:
            time.sleep(5)

            # Poll with retry — handle transient errors gracefully
            try:
                url = f"{args.base}/evolve/{task_id}"
                resp = requests.get(url, timeout=10)
                if resp.status_code == 404:
                    poll_errors += 1
                    if poll_errors > 5:
                        print(f"\nTask {task_id} not found. It may have completed or crashed.")
                        print(f"Check: trading status")
                        break
                    continue
                resp.raise_for_status()
                s = resp.json()
                poll_errors = 0  # reset on success
            except requests.RequestException:
                poll_errors += 1
                if poll_errors > 5:
                    print(f"\nLost connection to API.")
                    break
                continue

            # Show phase changes
            if s.get("phase") and s["phase"] != last_phase:
                last_phase = s["phase"]
                print(f"  Phase: {last_phase}")

            # Show iteration completions
            if s["current_iteration"] > last_iter:
                last_iter = s["current_iteration"]
                result_str = s.get("last_result") or "..."
                hyp = s.get("last_hypothesis") or "loading"
                print(f"  [{s['current_iteration']}/{s['max_iterations']}] "
                      f"{result_str} | {s['phase']} | Sharpe={s['best_sharpe']:.3f} | {hyp}")

            # Check for terminal states
            if s["status"] in ("completed", "failed", "cancelled"):
                print(f"\nEvolution {s['status']}.")
                if s.get("error"):
                    print(f"Error: {s['error'][:300]}")
                print(f"Final Sharpe: {s['best_sharpe']:.3f}")

                # Show iteration log summary
                for entry in s.get("iterations_log", []):
                    print(f"  Exp #{entry.get('experiment', '?')}: {entry.get('result', '?')} | "
                          f"{entry.get('hypothesis', '?')} | Sharpe={entry.get('best_sharpe', 0):.3f}")
                break
    except KeyboardInterrupt:
        print(f"\nDetached. Task {task_id} still running.")
        print(f"Resume:  trading poll {task_id}")


def cmd_poll(args):
    """Poll evolution status."""
    path = f"/evolve/{args.task_id}" if args.task_id != "latest" else "/evolve/latest"
    s = api("get", path, args.base)
    print(f"Task:       {s['task_id']}")
    print(f"Status:     {s['status']}")
    print(f"Iteration:  {s['current_iteration']}/{s['max_iterations']}")
    print(f"Phase:      {s['phase']}")
    print(f"Sharpe:     {s['best_sharpe']:.3f}")
    print(f"Elapsed:    {s['elapsed_seconds']:.0f}s")
    if s.get("last_hypothesis"):
        print(f"Last hyp:   {s['last_hypothesis']}")
    if s.get("last_result"):
        print(f"Last result: {s['last_result']}")
    if s.get("error"):
        print(f"Error:      {s['error'][:200]}")

    if s.get("iterations_log"):
        print(f"\nIteration log:")
        for entry in s["iterations_log"][-10:]:
            print(f"  [{entry['iteration']}] {entry['result']} | {entry['hypothesis']} | Sharpe={entry['best_sharpe']:.3f}")


def cmd_cancel(args):
    """Cancel a running evolution."""
    result = api("delete", f"/evolve/{args.task_id}", args.base)
    print(result.get("message", "Cancelled"))


def cmd_strategy(args):
    """Show current strategy."""
    s = api("get", "/strategy", args.base)
    if args.code:
        print(s["code"])
    else:
        print(f"Hash:     {s['hash']}")
        print(f"Modified: {s['last_modified']}")
        print(f"Lines:    {len(s['code'].splitlines())}")
        print(f"\nUse --code to print the full strategy code.")


def cmd_experiments(args):
    """List experiments."""
    params = {"limit": args.limit}
    if args.passed:
        params["passed_only"] = True
    exps = api("get", "/experiments", args.base, params=params)

    if not exps:
        print("No experiments yet.")
        return

    print(f"{'ID':>4} {'City':<5} {'OOS Sharpe':>11} {'OOS PnL':>9} {'Trades':>7} {'Result':<10} {'Hypothesis'}")
    print("-" * 80)
    for e in exps:
        result = "COMMIT" if e["committed"] else ("PASS" if e["passed"] else "FAIL")
        print(f"{e['exp_id']:>4} {e['city']:<5} {e['oos_sharpe']:>11.3f} ${e['oos_pnl']:>7.2f} {e['oos_trades']:>7} {result:<10} {e['notes'][:30]}")


def cmd_reflections(args):
    """Show reflection journal."""
    refs = api("get", "/reflections", args.base, params={"limit": args.limit})

    if not refs:
        print("No reflections yet.")
        return

    for ref in refs:
        print(f"\n{'='*60}")
        print(f"Exp #{ref['exp_num']} — {ref['verdict']}")
        print(f"{'='*60}")
        if args.full:
            print(ref["body"])
        else:
            print(f"  {ref['title'][:100]}")


def cmd_cities(args):
    """List available cities."""
    cities = api("get", "/cities", args.base)
    print(f"{'Code':<6} {'Name':<20} {'Station':<8} {'Kalshi High'}")
    print("-" * 55)
    for c in cities:
        print(f"{c['code']:<6} {c['name']:<20} {c['nws_station']:<8} {c['kalshi_high']}")


def cmd_markets(args):
    """Show live market data for a city."""
    data = api("get", f"/markets/{args.city}", args.base)
    print(f"Markets for {data.get('city_name', args.city)}:")
    contracts = data.get("contracts", {})
    if isinstance(contracts, dict):
        for ticker, info in contracts.items():
            if isinstance(info, dict):
                print(f"  {ticker}: bid={info.get('yes_bid', '?')} ask={info.get('yes_ask', '?')}")
            else:
                print(f"  {ticker}: {info}")
    else:
        print(json.dumps(contracts, indent=2)[:500])


def cmd_predict(args):
    """Run live prediction against current Kalshi markets."""
    data = api("get", f"/predict/{args.city}", args.base)

    if "error" in data and "predictions" not in data:
        print(f"Error: {data.get('error') or data.get('detail', 'Unknown error')}")
        return
    print(f"Live Prediction: {data.get('city_name', args.city)} ({data.get('date', '?')})")
    print(f"Strategy: {data.get('strategy_hash', '?')}")
    weather = data.get("weather", {})
    print(f"Forecast high: {weather.get('forecast_high', '?')}°F")
    tradeable = data.get('tradeable_contracts', data.get('open_contracts', 0))
    total_open = data.get('open_contracts', 0)
    print(f"Open contracts: {total_open} ({tradeable} with liquidity)")

    preds = data.get("predictions", {})
    if not preds:
        print("\nNo predictions — strategy found no edge in current markets.")
        if data.get("message"):
            print(f"  {data['message']}")
        if data.get("error"):
            print(f"  Error: {data['error']}")
        return

    print(f"\n{'Ticker':<45} {'Side':<5} {'Conf':>6} {'Mkt Price':>10}")
    print("-" * 70)
    for ticker, pred in preds.items():
        print(f"{ticker:<45} {pred.get('side', '?'):<5} {pred.get('confidence', 0):>6.1%} {pred.get('market_price', 0):>9}c")


def cmd_backtest(args):
    """Run backtest using real Kalshi settled data."""
    data = api("get", f"/backtest/{args.city}", args.base, params={"days": args.days})

    print(f"Backtest: {data.get('city_name', args.city)}")
    print(f"Settled markets: {data.get('settled_markets', 0)}")
    print(f"Unique dates: {data.get('unique_dates', 0)}")

    results = data.get("results", [])
    if not results:
        print("No backtest results.")
        return

    print(f"\n{'Date':<12} {'Contracts':>10} {'Winner'}")
    print("-" * 60)
    for r in results[-20:]:
        print(f"{r['date']:<12} {r['n_contracts']:>10} {r.get('winning_ticker', 'N/A')}")


def cmd_settled(args):
    """Show settled Kalshi markets."""
    data = api("get", f"/settled/{args.city}", args.base, params={"limit": args.limit})

    print(f"Settled markets for {args.city}: {data.get('total', 0)} total")

    markets = data.get("markets", [])
    if not markets:
        print("No settled markets found.")
        return

    print(f"\n{'Ticker':<45} {'Result':<8} {'Close Time'}")
    print("-" * 75)
    for m in markets[:args.limit]:
        close = m.get("close_time", "?")[:19]
        print(f"{m.get('ticker', '?'):<45} {m.get('result', '?'):<8} {close}")


def cmd_demo(args):
    """Walk-forward demo using real settled Kalshi data."""
    print(f"Running walk-forward demo for {args.city} ({args.days} days)...")
    print(f"Fetching real settled Kalshi markets and replaying...\n")

    data = api("get", f"/demo/{args.city}", args.base, params={"days": args.days})

    print(f"{'='*70}")
    print(f"  Walk-Forward Demo: {data.get('city_name', args.city)}")
    print(f"{'='*70}")
    print(f"  Days traded:    {data.get('days_traded', 0)} / {data.get('days_available', 0)}")
    print(f"  Total trades:   {data.get('total_trades', 0)}")
    print(f"  Wins:           {data.get('wins', 0)}")
    print(f"  Losses:         {data.get('losses', 0)}")
    print(f"  Win rate:       {data.get('win_rate', 0):.1%}")
    print(f"  Cumulative PnL: ${data.get('cumulative_pnl', 0):.2f}")
    print(f"  Sharpe ratio:   {data.get('sharpe_ratio', 0):.3f}")
    print(f"{'='*70}")

    trade_log = data.get("trade_log", [])
    if trade_log:
        print(f"\n{'Date':<12} {'Trades':>7} {'Day PnL':>9} {'Cum PnL':>9}")
        print("-" * 42)
        for day in trade_log:
            pnl_str = f"${day['day_pnl']:+.2f}"
            cum_str = f"${day['cumulative_pnl']:+.2f}"
            print(f"{day['date']:<12} {day['n_trades']:>7} {pnl_str:>9} {cum_str:>9}")

        if args.verbose:
            print(f"\nDetailed trades:")
            for day in trade_log:
                print(f"\n  {day['date']}:")
                for t in day["trades"]:
                    result = "WIN" if t["won"] else "LOSS"
                    print(f"    {t['ticker']:<40} {t['side']:<4} conf={t['confidence']:.0%} "
                          f"mkt={t['market_price']}c {result} ${t['pnl']:+.4f}")


def cmd_steer(args):
    """View or update research direction."""
    if args.set:
        content = " ".join(args.set)
        result = api("post", "/steer", args.base, json={"content": content})
        print(f"Updated research direction.")
        print(f"\nPrevious:\n{result['previous'][:200]}")
        print(f"\nNew:\n{result['updated']}")
    else:
        result = api("get", "/steer", args.base)
        content = result.get("content", "")
        if content:
            print(content)
        else:
            print("No steering file set. Use: cli.py steer --set 'Focus on ML strategies...'")


def main():
    parser = argparse.ArgumentParser(
        description="Climate Trading Agent CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  cli.py status                          Show agent status
  cli.py evolve --cities AUS DEN         Start evolution for Austin + Denver
  cli.py evolve -n 5 --follow            Run 5 iterations and follow progress
  cli.py experiments                     List recent experiments
  cli.py experiments --passed            Show only passing experiments
  cli.py strategy --code                 Print current strategy code
  cli.py reflections --full              Show full reflection journal
  cli.py markets AUS                     Live Kalshi market data for Austin
  cli.py steer --set "Focus on ML"       Update research direction
  cli.py cities                          List available cities
  cli.py predict AUS                     Live prediction for Austin
  cli.py demo AUS --days 30             Walk-forward demo with real settled data
  cli.py demo AUS --days 30 -v          Verbose demo with trade-by-trade detail
  cli.py backtest AUS --days 90          Backtest with real Kalshi data
  cli.py settled AUS                     Show settled Kalshi markets
        """,
    )
    parser.add_argument("--base", default=DEFAULT_BASE, help=f"API base URL (default: {DEFAULT_BASE})")

    sub = parser.add_subparsers(dest="command")

    # status
    sub.add_parser("status", help="Show agent status")

    # evolve
    p_evolve = sub.add_parser("evolve", help="Start evolution run")
    p_evolve.add_argument("--cities", nargs="+", default=["NYC", "CHI"], help="Cities to trade")
    p_evolve.add_argument("-n", "--iterations", type=int, default=10, help="Max iterations")
    p_evolve.add_argument("--lookback", type=int, default=365, help="Days of history")
    p_evolve.add_argument("-f", "--follow", action="store_true", help="Follow progress in real-time")

    # poll
    p_poll = sub.add_parser("poll", help="Poll evolution status")
    p_poll.add_argument("task_id", help="Task ID to poll")

    # cancel
    p_cancel = sub.add_parser("cancel", help="Cancel running evolution")
    p_cancel.add_argument("task_id", help="Task ID to cancel")

    # strategy
    p_strat = sub.add_parser("strategy", help="Show current strategy")
    p_strat.add_argument("--code", action="store_true", help="Print full strategy code")

    # experiments
    p_exp = sub.add_parser("experiments", help="List experiments")
    p_exp.add_argument("--limit", type=int, default=20, help="Number to show")
    p_exp.add_argument("--passed", action="store_true", help="Only show passed experiments")

    # reflections
    p_ref = sub.add_parser("reflections", help="Show reflection journal")
    p_ref.add_argument("--limit", type=int, default=10, help="Number to show")
    p_ref.add_argument("--full", action="store_true", help="Show full journal entries")

    # cities
    sub.add_parser("cities", help="List available cities")

    # markets
    p_mkt = sub.add_parser("markets", help="Live Kalshi market data")
    p_mkt.add_argument("city", help="City code (e.g. AUS, DEN)")

    # demo
    p_demo = sub.add_parser("demo", help="Walk-forward demo with real settled Kalshi data")
    p_demo.add_argument("city", help="City code (e.g. AUS, DEN)")
    p_demo.add_argument("--days", type=int, default=30, help="Days to replay")
    p_demo.add_argument("-v", "--verbose", action="store_true", help="Show trade-by-trade detail")

    # predict
    p_pred = sub.add_parser("predict", help="Live prediction against Kalshi markets")
    p_pred.add_argument("city", help="City code (e.g. AUS, DEN)")

    # backtest
    p_bt = sub.add_parser("backtest", help="Backtest with real Kalshi settled data")
    p_bt.add_argument("city", help="City code (e.g. AUS, DEN)")
    p_bt.add_argument("--days", type=int, default=90, help="Days to backtest")

    # settled
    p_settled = sub.add_parser("settled", help="Show settled Kalshi markets")
    p_settled.add_argument("city", help="City code (e.g. AUS, DEN)")
    p_settled.add_argument("--limit", type=int, default=30, help="Number to show")

    # steer
    p_steer = sub.add_parser("steer", help="View or update research direction")
    p_steer.add_argument("--set", nargs="+", help="Set new research direction")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(0)

    commands = {
        "status": cmd_status,
        "evolve": cmd_evolve,
        "poll": cmd_poll,
        "cancel": cmd_cancel,
        "strategy": cmd_strategy,
        "experiments": cmd_experiments,
        "reflections": cmd_reflections,
        "cities": cmd_cities,
        "markets": cmd_markets,
        "steer": cmd_steer,
        "demo": cmd_demo,
        "predict": cmd_predict,
        "backtest": cmd_backtest,
        "settled": cmd_settled,
    }
    commands[args.command](args)


if __name__ == "__main__":
    main()
