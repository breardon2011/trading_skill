"""
Self-Evolving Trading Agent — Web Dashboard
Run: python3.9 dashboard.py
Opens on http://localhost:8050
"""

import asyncio
import csv
import glob
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

BASE_DIR = Path(__file__).parent
TSV_PATH = BASE_DIR / "experiment_log.tsv"
RESULTS_DIR = BASE_DIR / "results"

app = FastAPI(title="Self-Evolving Trading Agent Dashboard")

# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

def load_experiments() -> List[dict]:
    """Load experiment_log.tsv, deduplicate multi-city rows (keep first)."""
    rows: List[dict] = []
    seen_ids: set = set()
    if not TSV_PATH.exists():
        return rows
    with open(TSV_PATH, newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            eid = row["exp_id"].strip()
            if eid in seen_ids:
                continue
            seen_ids.add(eid)
            row["exp_id"] = int(eid)
            for k in ("is_accuracy", "is_sharpe", "oos_accuracy", "oos_sharpe",
                       "oos_edge", "oos_pnl", "oos_brier"):
                row[k] = float(row.get(k, 0) or 0)
            for k in ("is_trades", "oos_trades"):
                row[k] = int(row.get(k, 0) or 0)
            row["passed"] = row.get("passed", "").strip().lower() == "true"
            row["committed"] = row.get("committed", "").strip().lower() == "true"
            row["pitfalls"] = row.get("pitfalls", "").strip()
            row["notes"] = row.get("notes", "").strip()
            rows.append(row)
    return rows


def load_metrics(exp_id: int) -> Optional[dict]:
    p = RESULTS_DIR / f"exp_{exp_id:04d}" / "metrics.json"
    if p.exists():
        with open(p) as f:
            return json.load(f)
    return None


def load_all_metrics() -> Dict[int, dict]:
    out = {}
    for p in sorted(glob.glob(str(RESULTS_DIR / "exp_*" / "metrics.json"))):
        with open(p) as f:
            d = json.load(f)
        out[d["experiment"]] = d
    return out


# ---------------------------------------------------------------------------
# API endpoints
# ---------------------------------------------------------------------------

@app.get("/api/experiments")
def api_experiments():
    return JSONResponse(content=load_experiments())


@app.get("/api/experiments/{exp_id}")
def api_experiment_detail(exp_id: int):
    m = load_metrics(exp_id)
    if m is None:
        raise HTTPException(404, f"No metrics found for exp {exp_id}")
    return JSONResponse(content=m)


@app.get("/api/strategy/{exp_id}")
def api_strategy(exp_id: int):
    """Return the strategy snapshot code for an experiment."""
    p = RESULTS_DIR / f"exp_{exp_id:04d}" / "strategy_snapshot.py"
    if p.exists():
        return JSONResponse(content={"exp_id": exp_id, "code": p.read_text()})
    # Fallback: try current strategy.py
    curr = BASE_DIR / "strategy.py"
    if curr.exists():
        return JSONResponse(content={"exp_id": exp_id, "code": curr.read_text(), "note": "current strategy (no snapshot)"})
    raise HTTPException(404, f"No strategy found for exp {exp_id}")


@app.get("/api/refresh")
def api_refresh():
    """Return fresh data for the dashboard."""
    exps = load_experiments()
    metrics = load_all_metrics()
    total = len(exps)
    passed = sum(1 for e in exps if e["passed"])
    passing = [e["oos_sharpe"] for e in exps if e["passed"]]
    best_sharpe = max(passing) if passing else 0

    pitfall_counts: Dict[str, int] = {}
    for e in exps:
        pf = e["pitfalls"]
        if pf and pf != "clean":
            for token in pf.split(";"):
                token = token.strip()
                if token:
                    ptype = token.split("(")[0].strip()
                    pitfall_counts[ptype] = pitfall_counts.get(ptype, 0) + 1

    return JSONResponse(content={
        "experiments": exps,
        "metrics": {str(k): v for k, v in metrics.items()},
        "stats": {
            "total": total,
            "passed": passed,
            "pass_rate": f"{100*passed/total:.0f}" if total else "0",
            "best_sharpe": best_sharpe,
        },
        "pitfalls": pitfall_counts,
    })


# ---------------------------------------------------------------------------
# Reset endpoint
# ---------------------------------------------------------------------------

@app.post("/api/reset")
def api_reset():
    """Back up and clear experiment data for a fresh demo."""
    import shutil
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = BASE_DIR / f"backup_{ts}"
    backup.mkdir(exist_ok=True)
    # Backup TSV
    if TSV_PATH.exists():
        shutil.copy2(TSV_PATH, backup / "experiment_log.tsv")
        # Rewrite with just the header
        with open(TSV_PATH) as f:
            header = f.readline()
        with open(TSV_PATH, "w") as f:
            f.write(header)
    # Backup results
    if RESULTS_DIR.exists():
        shutil.copytree(RESULTS_DIR, backup / "results")
        shutil.rmtree(RESULTS_DIR)
        RESULTS_DIR.mkdir()
    # Clear JOURNAL.md
    journal = BASE_DIR / "JOURNAL.md"
    if journal.exists():
        shutil.copy2(journal, backup / "JOURNAL.md")
        journal.write_text("# Research Journal\n\n")
    # Clear HEARTBEAT.md
    heartbeat = BASE_DIR / "HEARTBEAT.md"
    if heartbeat.exists():
        shutil.copy2(heartbeat, backup / "HEARTBEAT.md")
        heartbeat.write_text("# Agent Heartbeat\n\n**Status:** IDLE\n")
    return JSONResponse(content={"status": "reset", "backup": str(backup)})


# ---------------------------------------------------------------------------
# WebSocket for live agent output
# ---------------------------------------------------------------------------

agent_process = None

@app.websocket("/ws/run")
async def ws_run_agent(websocket: WebSocket):
    global agent_process
    await websocket.accept()

    try:
        # Receive the command config from frontend
        data = await websocket.receive_text()
        config = json.loads(data)
        cities = config.get("cities", "AUS")
        iterations = config.get("iterations", 1)
        directive = config.get("directive", "").strip()

        # Write directive to program.md if provided
        if directive:
            program_md = BASE_DIR / "program.md"
            program_content = f"""# Climate Trading Agent — Research Program

## Current Objective
{directive}

## Available Tools
- **Rule-based strategies**: predict() with handcrafted logic (thresholds, if/else)
- **ML strategies**: optional train() + predict() with sklearn/xgboost
- **Data**: NWS forecasts (with ~3F noise), climate normals, synthetic market prices

## Research Directives
1. Start with rule-based strategies to establish baselines
2. After 5+ experiments, try simple ML (logistic regression, gradient boosting)
3. ML models should have <=5 features and strong regularization
4. Always compare ML results against best rule-based baseline

## Anti-Patterns to Avoid
- Too many features (>5) on small dataset
- Using actual_high/actual_low in predict() (look-ahead bias!)
- Not handling missing data
"""
            program_md.write_text(program_content)

        cmd = [
            sys.executable, str(BASE_DIR / "main.py"),
            "--single-iteration" if iterations == 1 else f"--max-iterations={iterations}",
            "--cities", cities,
        ]

        await websocket.send_text(json.dumps({
            "type": "status",
            "message": f"Research directive: {directive or '(default)'}"
        }))
        await websocket.send_text(json.dumps({
            "type": "status",
            "message": f"Starting agent: {' '.join(cmd)}"
        }))

        # Run agent as subprocess, stream stdout+stderr
        agent_process = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=str(BASE_DIR),
        )

        async for line in agent_process.stdout:
            text = line.decode("utf-8", errors="replace")
            await websocket.send_text(json.dumps({
                "type": "log",
                "message": text,
            }))

        returncode = await agent_process.wait()
        agent_process = None

        await websocket.send_text(json.dumps({
            "type": "done",
            "returncode": returncode,
            "message": f"Agent finished with exit code {returncode}",
        }))

    except WebSocketDisconnect:
        if agent_process and agent_process.returncode is None:
            agent_process.terminate()
        agent_process = None
    except Exception as e:
        try:
            await websocket.send_text(json.dumps({
                "type": "error",
                "message": str(e),
            }))
        except:
            pass


# ---------------------------------------------------------------------------
# HTML Dashboard
# ---------------------------------------------------------------------------

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>Self-Evolving Trading Agent</title>
<style>
  :root {
    --bg: #0a0f1e;
    --card: #111827;
    --border: #1e293b;
    --text: #e2e8f0;
    --muted: #94a3b8;
    --green: #00d4aa;
    --red: #ff4757;
    --blue: #4a90d9;
    --purple: #a78bfa;
    --yellow: #ffd93d;
    --orange: #ff9f43;
  }
  * { margin:0; padding:0; box-sizing:border-box; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: 'Segoe UI', system-ui, -apple-system, sans-serif;
    line-height: 1.6;
  }
  .container { max-width: 1280px; margin: 0 auto; padding: 0 24px; }

  /* Hero */
  .hero {
    text-align: center;
    padding: 36px 0 28px;
    background: linear-gradient(180deg, #0f172a 0%, var(--bg) 100%);
    border-bottom: 1px solid var(--border);
  }
  .hero h1 {
    font-size: 2.2rem;
    font-weight: 700;
    background: linear-gradient(135deg, var(--green), var(--blue));
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    margin-bottom: 4px;
  }
  .hero .subtitle { color: var(--muted); font-size: 1rem; margin-bottom: 20px; }
  .stats-row {
    display: flex;
    justify-content: center;
    gap: 48px;
    flex-wrap: wrap;
  }
  .stat { text-align: center; }
  .stat .value { font-size: 2rem; font-weight: 700; color: var(--green); }
  .stat .value.red { color: var(--red); }
  .stat .label {
    font-size: 0.8rem; color: var(--muted);
    text-transform: uppercase; letter-spacing: 0.05em;
  }

  /* Sections */
  .section { padding: 28px 0; }
  .section-title {
    font-size: 1.2rem; font-weight: 600;
    margin-bottom: 14px; padding-left: 12px;
    border-left: 3px solid var(--blue);
  }
  .card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 20px 24px;
    margin-bottom: 20px;
  }

  /* Command input */
  .run-section {
    background: linear-gradient(135deg, rgba(0,212,170,0.05), rgba(74,144,217,0.05));
    border: 1px solid rgba(0,212,170,0.2);
    border-radius: 14px;
    padding: 24px;
    margin-top: 28px;
  }
  .run-section h2 {
    font-size: 1.1rem; font-weight: 600; margin-bottom: 12px;
    color: var(--green);
  }
  .run-form {
    display: flex; gap: 12px; flex-wrap: wrap; align-items: end;
  }
  .form-group { display: flex; flex-direction: column; gap: 4px; }
  .form-group label {
    font-size: 0.75rem; color: var(--muted);
    text-transform: uppercase; letter-spacing: 0.05em;
  }
  .form-group input, .form-group select {
    background: var(--bg); color: var(--text);
    border: 1px solid var(--border); border-radius: 8px;
    padding: 8px 14px; font-size: 0.9rem;
    outline: none;
  }
  .form-group input:focus, .form-group select:focus {
    border-color: var(--green);
  }
  .btn-run {
    background: var(--green); color: var(--bg);
    border: none; border-radius: 8px;
    padding: 8px 28px; font-size: 0.95rem;
    font-weight: 700; cursor: pointer;
    transition: all 0.2s;
    height: 38px;
  }
  .btn-run:hover { background: #00eabb; }
  .btn-run:disabled { opacity: 0.4; cursor: not-allowed; }
  .btn-stop {
    background: var(--red); color: white;
    border: none; border-radius: 8px;
    padding: 8px 20px; font-size: 0.95rem;
    font-weight: 700; cursor: pointer;
    height: 38px;
  }

  /* Terminal */
  .terminal {
    background: #000;
    border: 1px solid #333;
    border-radius: 10px;
    margin-top: 16px;
    overflow: hidden;
    display: none;
  }
  .terminal.active { display: block; }
  .terminal-header {
    background: #1a1a2e;
    padding: 8px 16px;
    display: flex; align-items: center; gap: 8px;
    border-bottom: 1px solid #333;
  }
  .terminal-dot {
    width: 10px; height: 10px; border-radius: 50%;
  }
  .terminal-dot.red { background: #ff5f57; }
  .terminal-dot.yellow { background: #febc2e; }
  .terminal-dot.green { background: #28c840; }
  .terminal-title {
    color: var(--muted); font-size: 0.8rem;
    margin-left: 8px; font-family: monospace;
  }
  .terminal-body {
    padding: 16px;
    max-height: 500px;
    overflow-y: auto;
    font-family: 'SF Mono', 'Fira Code', 'Consolas', monospace;
    font-size: 0.82rem;
    line-height: 1.5;
    color: #a0d0a0;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .terminal-body .log-status { color: var(--green); font-weight: bold; }
  .terminal-body .log-error { color: var(--red); }
  .terminal-body .log-highlight { color: var(--yellow); }
  .terminal-body .log-dim { color: #666; }

  /* Spinner */
  .spinner {
    display: inline-block;
    width: 14px; height: 14px;
    border: 2px solid var(--green);
    border-top-color: transparent;
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
    margin-right: 6px;
    vertical-align: middle;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  /* Reflections */
  .reflection-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 18px 22px;
    margin-bottom: 14px;
  }
  .reflection-card.highlight {
    border-color: var(--green);
    box-shadow: 0 0 20px rgba(0,212,170,0.08);
  }
  .reflection-card .exp-header {
    display: flex; align-items: center; gap: 8px;
    margin-bottom: 8px;
  }
  .exp-badge {
    display: inline-block;
    padding: 2px 10px;
    border-radius: 6px;
    font-size: 0.8rem;
    font-weight: 700;
  }
  .exp-badge.pass { background: rgba(0,212,170,0.15); color: var(--green); }
  .exp-badge.fail { background: rgba(255,71,87,0.15); color: var(--red); }
  .reflection-card .hypothesis { font-weight: 600; font-size: 0.95rem; }
  .reflection-card .phase-tag {
    font-size: 0.75rem; color: var(--purple);
    text-transform: uppercase; letter-spacing: 0.05em;
  }
  .reflection-card .diagnosis {
    color: var(--muted); font-size: 0.88rem;
    margin: 8px 0; line-height: 1.5;
  }
  .reflection-card .insight {
    font-style: italic;
    color: var(--blue);
    font-size: 0.9rem;
    margin-top: 8px;
    padding: 10px 14px;
    border-left: 3px solid var(--blue);
    background: rgba(74,144,217,0.05);
    border-radius: 0 6px 6px 0;
  }
  .reflection-card .suggestions {
    color: var(--green);
    font-size: 0.85rem;
    margin-top: 8px;
    padding: 8px 14px;
    border-left: 3px solid var(--green);
    background: rgba(0,212,170,0.05);
    border-radius: 0 6px 6px 0;
  }
  .pivot-arrow {
    text-align: center;
    color: var(--green);
    font-size: 1.2rem;
    margin: 10px 0;
    letter-spacing: 0.15em;
    font-weight: 600;
  }

  /* Pitfalls */
  .pitfall-grid {
    display: flex; gap: 14px; flex-wrap: wrap;
  }
  .pitfall-chip {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 20px;
    text-align: center;
    min-width: 140px;
  }
  .pitfall-chip .count {
    font-size: 1.6rem; font-weight: 700; color: var(--red);
  }
  .pitfall-chip .name {
    font-size: 0.8rem; color: var(--muted); margin-top: 2px;
  }
  .pitfall-chip .severity {
    font-size: 0.7rem; color: var(--orange); margin-top: 2px;
  }

  /* Badge */
  .badge {
    display: inline-block;
    padding: 2px 10px;
    border-radius: 9999px;
    font-size: 0.75rem;
    font-weight: 600;
  }
  .badge.pass { background: rgba(0,212,170,0.15); color: var(--green); }
  .badge.fail { background: rgba(255,71,87,0.15); color: var(--red); }
  .mono { font-family: 'SF Mono', 'Fira Code', monospace; font-size: 0.85rem; }

  /* Strategy code viewer */
  .strategy-actions {
    display: flex; gap: 8px; margin-top: 10px;
  }
  .btn-sm {
    background: rgba(74,144,217,0.15); color: var(--blue);
    border: 1px solid rgba(74,144,217,0.3); border-radius: 6px;
    padding: 4px 14px; font-size: 0.78rem;
    font-weight: 600; cursor: pointer;
    transition: all 0.2s;
  }
  .btn-sm:hover { background: rgba(74,144,217,0.25); }
  .btn-sm.green {
    background: rgba(0,212,170,0.15); color: var(--green);
    border-color: rgba(0,212,170,0.3);
  }
  .btn-sm.green:hover { background: rgba(0,212,170,0.25); }
  .strategy-code {
    display: none;
    margin-top: 10px;
    background: #000;
    border: 1px solid #333;
    border-radius: 8px;
    overflow: hidden;
  }
  .strategy-code.open { display: block; }
  .strategy-code-header {
    background: #1a1a2e;
    padding: 6px 14px;
    display: flex; justify-content: space-between; align-items: center;
    border-bottom: 1px solid #333;
  }
  .strategy-code-header span {
    font-family: monospace; font-size: 0.78rem; color: var(--muted);
  }
  .strategy-code pre {
    padding: 14px;
    max-height: 400px;
    overflow: auto;
    font-family: 'SF Mono', 'Fira Code', 'Consolas', monospace;
    font-size: 0.8rem;
    line-height: 1.5;
    color: #c9d1d9;
    white-space: pre;
    tab-size: 4;
  }
  .strategy-code pre .kw { color: #ff79c6; }
  .strategy-code pre .fn { color: #50fa7b; }
  .strategy-code pre .str { color: #f1fa8c; }
  .strategy-code pre .comment { color: #6272a4; }
  .strategy-code pre .num { color: #bd93f9; }

  footer {
    text-align: center;
    padding: 28px 0;
    color: var(--muted);
    font-size: 0.78rem;
    border-top: 1px solid var(--border);
  }
</style>
</head>
<body>

<!-- Hero -->
<div class="hero">
  <div class="container">
    <h1>Self-Evolving Trading Agent</h1>
    <p class="subtitle">Autonomous climate derivatives research &mdash; Kalshi markets</p>
    <div class="stats-row" id="statsRow">
      <div class="stat"><div class="value" id="statTotal">-</div><div class="label">Experiments</div></div>
      <div class="stat"><div class="value" id="statPassRate">-</div><div class="label">Pass Rate</div></div>
      <div class="stat"><div class="value" id="statBestSharpe">-</div><div class="label">Best Sharpe (Passing)</div></div>
    </div>
  </div>
</div>

<div class="container">

  <!-- Run Agent -->
  <div class="run-section">
    <h2>Research Directive</h2>
    <div class="form-group" style="margin-bottom:12px;">
      <label>What should the agent research?</label>
      <input type="text" id="inputDirective" placeholder="e.g. find long shot bias in climate market on kalshi"
        style="width:100%; padding:10px 16px; font-size:1rem;" />
    </div>
    <div class="run-form">
      <div class="form-group">
        <label>Market</label>
        <select id="inputCities">
          <option value="AUS">Austin (AUS)</option>
          <option value="CHI">Chicago (CHI)</option>
          <option value="NYC">New York (NYC)</option>
          <option value="AUS CHI">AUS + CHI</option>
        </select>
      </div>
      <div class="form-group">
        <label>Iterations</label>
        <select id="inputIter">
          <option value="3" selected>3</option>
          <option value="1">1</option>
          <option value="5">5</option>
          <option value="10">10</option>
        </select>
      </div>
      <button class="btn-run" id="btnRun" onclick="runAgent()">Run Agent</button>
      <button class="btn-stop" id="btnStop" onclick="stopAgent()" style="display:none">Stop</button>
      <button class="btn-sm" onclick="resetAgent()" style="margin-left:auto; padding:8px 16px; font-size:0.85rem;">Reset</button>
    </div>

    <!-- Terminal -->
    <div class="terminal" id="terminal">
      <div class="terminal-header">
        <div class="terminal-dot red"></div>
        <div class="terminal-dot yellow"></div>
        <div class="terminal-dot green"></div>
        <span class="terminal-title" id="termTitle">agent output</span>
      </div>
      <div class="terminal-body" id="termBody"></div>
    </div>
  </div>

  <!-- Reflection Chain -->
  <div class="section">
    <h2 class="section-title">Reflection Chain &mdash; The Agent's Learning Journey</h2>
    <div id="reflections"><div style="color:var(--muted)">Loading...</div></div>
  </div>

  <!-- Pitfall Summary -->
  <div class="section">
    <h2 class="section-title">Pitfall Detection Summary</h2>
    <p style="color:var(--muted); font-size:0.85rem; margin-bottom:12px;">
      Automated quality checks that catch common research mistakes before they reach production.
    </p>
    <div class="pitfall-grid" id="pitfalls"></div>
  </div>

</div>

<footer>
  Self-Evolving Trading Agent &bull; AGI House Skill Day &bull; Track 3: Self-Improving Skills
</footer>

<script>
let ws = null;

// ---- Run Agent via WebSocket ----
function runAgent() {
  const directive = document.getElementById('inputDirective').value;
  const cities = document.getElementById('inputCities').value;
  const iterations = parseInt(document.getElementById('inputIter').value);
  const terminal = document.getElementById('terminal');
  const termBody = document.getElementById('termBody');
  const btnRun = document.getElementById('btnRun');
  const btnStop = document.getElementById('btnStop');
  const termTitle = document.getElementById('termTitle');

  terminal.classList.add('active');
  termBody.innerHTML = '';
  btnRun.disabled = true;
  btnStop.style.display = 'inline-block';
  termTitle.innerHTML = '<span class="spinner"></span> agent running...';

  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  ws = new WebSocket(`${proto}//${location.host}/ws/run`);

  ws.onopen = () => {
    ws.send(JSON.stringify({ directive, cities, iterations }));
    if (directive) appendLog('status', `Research directive: "${directive}"`);
    appendLog('status', `Starting agent: cities=${cities}, iterations=${iterations}`);
  };

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    if (data.type === 'log') {
      appendLog('log', data.message);
    } else if (data.type === 'status') {
      appendLog('status', data.message);
    } else if (data.type === 'done') {
      appendLog('status', data.message);
      termTitle.textContent = data.returncode === 0 ? 'agent finished' : 'agent failed';
      btnRun.disabled = false;
      btnStop.style.display = 'none';
      refreshData();
    } else if (data.type === 'error') {
      appendLog('error', data.message);
      btnRun.disabled = false;
      btnStop.style.display = 'none';
    }
  };

  ws.onclose = () => {
    btnRun.disabled = false;
    btnStop.style.display = 'none';
    termTitle.textContent = 'agent stopped';
  };
}

function stopAgent() {
  if (ws) ws.close();
  document.getElementById('btnRun').disabled = false;
  document.getElementById('btnStop').style.display = 'none';
}

function appendLog(type, text) {
  const body = document.getElementById('termBody');
  const span = document.createElement('span');

  // Color-code log lines
  if (type === 'status') {
    span.className = 'log-status';
  } else if (type === 'error') {
    span.className = 'log-error';
  } else {
    // Highlight important lines
    const t = text.toLowerCase();
    if (t.includes('pass') || t.includes('commit') || t.includes('sharpe')) {
      span.className = 'log-highlight';
    } else if (t.includes('fail') || t.includes('revert') || t.includes('error')) {
      span.className = 'log-error';
    } else if (t.includes('───') || t.includes('---') || t.includes('===')) {
      span.className = 'log-dim';
    }
  }

  span.textContent = text;
  body.appendChild(span);
  body.scrollTop = body.scrollHeight;
}

// ---- Refresh data from API ----
async function refreshData() {
  try {
    const resp = await fetch('/api/refresh');
    const data = await resp.json();
    renderStats(data.stats);
    renderReflections(data.experiments, data.metrics);
    renderPitfalls(data.pitfalls);
  } catch (e) {
    console.error('refresh failed', e);
  }
}

function renderStats(stats) {
  document.getElementById('statTotal').textContent = stats.total || '0';
  document.getElementById('statPassRate').textContent = (stats.pass_rate || '0') + '%';
  const sharpeEl = document.getElementById('statBestSharpe');
  const sharpe = stats.best_sharpe || 0;
  sharpeEl.textContent = stats.total > 0 ? sharpe.toFixed(2) : '0.00';
  sharpeEl.className = 'value' + (sharpe < 0 ? ' red' : '');
}

function renderReflections(exps, metrics) {
  const container = document.getElementById('reflections');
  container.innerHTML = '';

  if (exps.length === 0) {
    container.innerHTML = '<div style="color:var(--muted)">No experiments yet. Enter a research directive and click Run Agent.</div>';
    return;
  }

  // Show ALL experiments sorted by ID
  const sorted = [...exps].sort((a, b) => a.exp_id - b.exp_id);

  sorted.forEach((exp, idx) => {
    const id = exp.exp_id;
    const m = metrics[id] || {};
    const r = m.reflection || null;
    const passed = exp.passed;
    const isHighlight = passed;

    // Pivot arrow between consecutive fail -> pass
    if (idx > 0) {
      const prevPassed = sorted[idx - 1].passed;
      if (!prevPassed && passed) {
        const arrow = document.createElement('div');
        arrow.className = 'pivot-arrow';
        arrow.innerHTML = '&#x25BC; PIVOT: failure drives learning &#x25BC;';
        container.appendChild(arrow);
      }
    }

    const card = document.createElement('div');
    card.className = 'reflection-card' + (isHighlight ? ' highlight' : '');

    const hypothesis = m.hypothesis || exp.notes || 'Unknown';
    const phase = m.phase || 'explore';

    let html = `
      <div class="exp-header">
        <span class="exp-badge ${passed ? 'pass' : 'fail'}">Exp #${id} ${passed ? 'PASS' : 'FAIL'}</span>
        <span class="phase-tag">${phase}</span>
      </div>
      <div class="hypothesis">${hypothesis}</div>
      <div style="font-size:0.82rem; color:var(--muted); margin:6px 0;">
        OOS Sharpe: <span style="color:${exp.oos_sharpe >= 0 ? 'var(--green)' : 'var(--red)'}">${exp.oos_sharpe.toFixed(2)}</span>
        &nbsp;|&nbsp; Trades: ${exp.oos_trades}
        &nbsp;|&nbsp; City: ${exp.city}
        &nbsp;|&nbsp; Pitfalls: ${exp.pitfalls === 'clean' ? '<span style="color:var(--green)">clean</span>' : '<span style="color:var(--red)">' + exp.pitfalls + '</span>'}
      </div>
    `;

    if (r) {
      html += `<div class="diagnosis">${r.diagnosis}</div>`;
      html += `<div class="insight">${r.key_insight}</div>`;
      if (r.suggestions) {
        let sug = r.suggestions;
        if (typeof sug === 'object') sug = Object.values(sug).join(' ');
        html += `<div class="suggestions"><strong>Next steps:</strong> ${sug}</div>`;
      }
    }

    // Strategy code viewer
    html += `
      <div class="strategy-actions">
        <button class="btn-sm" onclick="toggleStrategy(${id}, this)">View Strategy Code</button>
        <button class="btn-sm green" onclick="downloadStrategy(${id})">Download .py</button>
      </div>
      <div class="strategy-code" id="strategy-${id}">
        <div class="strategy-code-header">
          <span>strategy_snapshot.py (exp #${id})</span>
          <button class="btn-sm" onclick="copyStrategy(${id})" style="margin:0;padding:2px 10px;">Copy</button>
        </div>
        <pre id="strategy-code-${id}">Loading...</pre>
      </div>
    `;

    card.innerHTML = html;
    container.appendChild(card);
  });
}

function renderPitfalls(pitfalls) {
  const container = document.getElementById('pitfalls');
  container.innerHTML = '';

  const entries = Object.entries(pitfalls).sort((a, b) => b[1] - a[1]);
  if (entries.length === 0) {
    container.innerHTML = '<div style="color:var(--muted)">All experiments clean — no pitfalls detected.</div>';
    return;
  }

  const descriptions = {
    'small_sample': 'Too few OOS trades for statistical significance',
    'overfit': 'In-sample accuracy >> out-of-sample accuracy',
    'look_ahead': 'Strategy may use future data in predictions',
    'suspicious_results': 'Results too good to be true',
    'data_snooping': 'Multiple hypothesis testing without correction',
    'seasonality': 'Edge driven by seasonal patterns only',
    'transaction_costs': 'Edge disappears after realistic fees',
    'ml_overfit': 'ML model memorizing training data',
  };

  entries.forEach(([name, count]) => {
    const chip = document.createElement('div');
    chip.className = 'pitfall-chip';
    chip.innerHTML = `
      <div class="count">${count}</div>
      <div class="name">${name}</div>
      <div class="severity">${descriptions[name] || ''}</div>
    `;
    container.appendChild(chip);
  });
}

// ---- Reset ----
async function resetAgent() {
  if (!confirm('Reset all experiment data? (Existing results will be backed up)')) return;
  try {
    const resp = await fetch('/api/reset', { method: 'POST' });
    const data = await resp.json();
    document.getElementById('terminal').classList.remove('active');
    refreshData();
  } catch (e) {
    alert('Reset failed: ' + e.message);
  }
}

// ---- Strategy viewer ----
const strategyCache = {};

async function toggleStrategy(expId, btn) {
  const codeDiv = document.getElementById(`strategy-${expId}`);
  if (codeDiv.classList.contains('open')) {
    codeDiv.classList.remove('open');
    btn.textContent = 'View Strategy Code';
    return;
  }
  codeDiv.classList.add('open');
  btn.textContent = 'Hide Strategy Code';

  if (strategyCache[expId]) {
    document.getElementById(`strategy-code-${expId}`).innerHTML = highlightPython(strategyCache[expId]);
    return;
  }

  try {
    const resp = await fetch(`/api/strategy/${expId}`);
    if (!resp.ok) {
      document.getElementById(`strategy-code-${expId}`).textContent = 'Strategy snapshot not found.';
      return;
    }
    const data = await resp.json();
    strategyCache[expId] = data.code;
    document.getElementById(`strategy-code-${expId}`).innerHTML = highlightPython(data.code);
  } catch (e) {
    document.getElementById(`strategy-code-${expId}`).textContent = 'Error loading strategy.';
  }
}

function downloadStrategy(expId) {
  const fetchAndDownload = async () => {
    let code = strategyCache[expId];
    if (!code) {
      const resp = await fetch(`/api/strategy/${expId}`);
      if (!resp.ok) { alert('Strategy not found'); return; }
      const data = await resp.json();
      code = data.code;
      strategyCache[expId] = code;
    }
    const blob = new Blob([code], {type: 'text/x-python'});
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `strategy_exp_${expId}.py`;
    a.click();
  };
  fetchAndDownload();
}

function copyStrategy(expId) {
  const code = strategyCache[expId] || '';
  navigator.clipboard.writeText(code);
}

function highlightPython(code) {
  // Escape HTML first
  let h = code.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  // Comments
  h = h.replace(/(#.*$)/gm, '<span class="comment">$1</span>');
  // Strings (single/double quoted, simple)
  h = h.replace(/"[^"]*"/g, '<span class="str">$&</span>');
  h = h.replace(/'[^']*'/g, '<span class="str">$&</span>');
  // Keywords
  const kws = 'def|class|import|from|return|if|elif|else|for|while|try|except|finally|with|as|in|not|and|or|is|None|True|False|self|lambda|yield|raise|pass|break|continue';
  h = h.replace(new RegExp('\\\\b(' + kws + ')\\\\b', 'g'), '<span class="kw">$1</span>');
  // Numbers
  h = h.replace(/\\b(\\d+\\.?\\d*)\\b/g, '<span class="num">$1</span>');
  return h;
}

// ---- Init ----
refreshData();
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def serve_dashboard():
    return DASHBOARD_HTML


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("Starting dashboard at http://localhost:8050")
    uvicorn.run(app, host="0.0.0.0", port=8050)
