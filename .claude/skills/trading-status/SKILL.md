---
name: trading-status
description: Quick status check on the trading agent — performance, experiments, current strategy.
allowed-tools: Bash(trading*), Bash(curl*), Bash(trading-api*), Bash(sleep*), Bash(nohup*)
---

# Trading Agent Status

Quick status check. Check if API is running, then get status:

```bash
curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/health 2>/dev/null && trading status || echo "API not running. Start it with: trading-api"
```

Summarize the output concisely.
