---
name: evolve
description: Self-improving Kalshi climate trading agent. Use for evolving strategies, checking status, viewing experiments, reflections, markets, or steering research direction.
allowed-tools: Bash(trading*), Bash(trading-api*), Bash(curl*), Bash(lsof*), Bash(sleep*), Bash(kill*), Read, Write
argument-hint: [status|evolve|experiments|reflections|strategy|markets|cities|steer]
---

# Self-Evolving Kalshi Climate Trading Agent

Uses the installed `trading` CLI which calls the API at localhost:8000.

## Step 1: Ensure the API is running

Before ANY command, check if the API is up:

```bash
curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/health 2>/dev/null || echo "down"
```

If the API is NOT running (curl fails or returns non-200), tell the user to start it in a separate terminal:
```
trading-api
```

Do NOT try to start the API in the background yourself — it needs to run in the user's terminal so they can see logs and stop it.

## Step 2: Run the command

Map `$ARGUMENTS` to the right CLI command. If no arguments given, run `trading status`.

| User says | Run |
|-----------|-----|
| (nothing) | `trading status` |
| status | `trading status` |
| evolve | `trading evolve --cities AUS CHI -n 5 --follow` |
| evolve --cities DEN -n 10 | `trading evolve --cities DEN -n 10 --follow` |
| experiments | `trading experiments` |
| experiments --passed | `trading experiments --passed` |
| reflections | `trading reflections --full` |
| strategy | `trading strategy` |
| strategy --code | `trading strategy --code` |
| demo AUS | `trading demo AUS --days 30` |
| demo AUS -v | `trading demo AUS --days 30 -v` |
| markets AUS | `trading markets AUS` |
| cities | `trading cities` |
| steer | `trading steer` |
| steer Focus on ML... | `trading steer --set "Focus on ML..."` |
| poll TASK_ID | `trading poll TASK_ID` |
| cancel TASK_ID | `trading cancel TASK_ID` |

**Always add `--follow` to evolve commands** unless the user specifically says "background" or "don't follow".

## Step 3: Report results

After running, summarize concisely:

For **status**: Show the key numbers in a clean format.

For **evolve**: Report each iteration's result as it comes in. At the end:
- Final Sharpe and whether it improved
- Number of iterations completed
- Key insight from the last reflection
- Suggest next action

For **experiments**: Highlight the best-performing experiment.

For **reflections**: Summarize the most recent reflection's key insight.

For **markets**: Format the contract prices in a readable table.

## Error Handling

- Connection refused → Start the API (Step 1)
- 409 Conflict → An evolution is already running. Show its status with `trading poll <task_id>` or offer to cancel
- 404 → Wrong task ID or experiment number. List available ones
- Any other error → Show the error message and suggest a fix
