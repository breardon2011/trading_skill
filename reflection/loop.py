"""
P3 — Reflection Loop: Calls Claude API, parses JSON output,
applies updates to semantic memory and strategy tree.
"""

import json
import os
import anthropic
from datetime import datetime, timezone
from dotenv import load_dotenv

load_dotenv()  # loads .env from project root

from reflection.prompt_builder import build_reflection_prompt
from memory.semantic import apply_update, bump_version, save_semantic, load_semantic
from memory.strategy_tree import StrategyTree
from memory.episodic import log_reflection, log_belief_change


def run_reflection(
    conn,
    eval_report: dict,
    semantic: dict,
    tree: StrategyTree,
    model: str = "claude-sonnet-4-6",
    dry_run: bool = False,
    semantic_path: str = None,
) -> dict:
    """Execute one reflection cycle.

    1. Build prompt with eval data + semantic memory + strategy tree
    2. Call Claude API
    3. Parse JSON response
    4. Apply semantic memory updates (with guardrails)
    5. Update strategy tree with new frontier nodes and gaps
    6. Log everything

    Returns:
        The parsed reflection result dict
    """
    version_before = semantic["version"]

    # Build the prompt
    tree_md = tree.to_markdown()
    prompt = build_reflection_prompt(eval_report, semantic, tree_md)

    if dry_run:
        print("=== DRY RUN — Reflection Prompt ===")
        print(prompt[:2000])
        print("...")
        return {"dry_run": True, "prompt_length": len(prompt)}

    # Call Claude API
    client = anthropic.Anthropic()
    msg = client.messages.create(
        model=model,
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )

    raw_response = msg.content[0].text

    # Parse JSON from response (handle markdown code blocks)
    json_str = raw_response
    if "```json" in json_str:
        json_str = json_str.split("```json")[1].split("```")[0]
    elif "```" in json_str:
        json_str = json_str.split("```")[1].split("```")[0]

    json_str = json_str.strip()

    # Try to parse; if truncated, attempt to repair by closing braces
    try:
        result = json.loads(json_str)
    except json.JSONDecodeError:
        # Count open vs close braces/brackets and try to close them
        open_braces = json_str.count("{") - json_str.count("}")
        open_brackets = json_str.count("[") - json_str.count("]")
        # Strip any trailing incomplete key-value pair
        # Find last complete comma or brace
        repair = json_str.rstrip()
        if repair.endswith(","):
            repair = repair[:-1]
        repair += "]" * open_brackets + "}" * open_braces
        try:
            result = json.loads(repair)
            print("    (repaired truncated JSON)")
        except json.JSONDecodeError:
            raise ValueError(f"Could not parse Claude response as JSON. First 500 chars: {json_str[:500]}")

    # Apply semantic memory updates
    changes_applied = []
    for update in result.get("semantic_updates", []):
        path = update["path"]
        new_val = update["new_value"]
        rationale = update.get("rationale", "")
        applied = apply_update(semantic, path, new_val)
        changes_applied.append(f"{path} -> {new_val} ({'applied' if applied else 'rejected'}): {rationale}")

    # Update beliefs
    if result.get("belief_updates"):
        semantic["beliefs"] = result["belief_updates"]

    # Bump version and save to the correct path
    version_after = bump_version(semantic)
    if semantic_path:
        save_semantic(semantic, semantic_path)
    else:
        save_semantic(semantic)

    # Update strategy tree
    gaps = result.get("coverage_gaps", [])
    if gaps:
        tree.add_coverage_gaps(gaps)

    frontier = result.get("new_frontier_node", {})
    if frontier and frontier.get("hypothesis"):
        tree.add_frontier_node(
            hypothesis=frontier["hypothesis"],
            parent_id=frontier.get("parent_id", "root"),
            rationale=frontier.get("rationale", ""),
        )

    # Log reflection event
    log_reflection(
        conn,
        version_before=version_before,
        version_after=version_after,
        overall_brier=eval_report.get("overall_brier", 0),
        failure_pattern=result.get("failure_pattern", ""),
        root_cause=result.get("root_cause", ""),
        changes_applied=json.dumps(changes_applied),
        frontier_hypothesis=frontier.get("hypothesis", ""),
    )

    # Log belief change
    log_belief_change(
        conn,
        strategy_version=version_after,
        summary=result.get("failure_pattern", "reflection cycle"),
        details=json.dumps(result, indent=2),
    )

    print(f"\n{'='*60}")
    print(f"REFLECTION COMPLETE: v{version_before} -> v{version_after}")
    print(f"Failure pattern: {result.get('failure_pattern', 'N/A')}")
    print(f"Root cause: {result.get('root_cause', 'N/A')}")
    print(f"Changes applied: {len(changes_applied)}")
    print(f"Expected Brier delta: {result.get('expected_brier_delta', 'N/A')}")
    if frontier.get("hypothesis"):
        print(f"New frontier: {frontier['hypothesis']}")
    print(f"{'='*60}\n")

    return result
