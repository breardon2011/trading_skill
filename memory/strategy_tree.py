"""
P2 — Strategy Tree: Hypothesis research graph with statuses and coverage gaps.
Tracks what has been tried, what worked, what's abandoned, and what's next.
"""

import json
import os
import uuid
from dataclasses import dataclass, field, asdict
from typing import Optional

TREE_PATH = "strategy/strategy_tree.json"


@dataclass
class StrategyNode:
    id: str
    hypothesis: str
    status: str  # active, validated, abandoned, hypothesized, frontier
    parent_id: Optional[str] = None
    children_ids: list[str] = field(default_factory=list)
    evidence: dict = field(default_factory=lambda: {
        "n_trades": 0,
        "brier_score": None,
        "brier_vs_parent": None,
        "confidence_p": None,
        "date_first_tested": None,
        "date_last_updated": None,
    })
    reflection_notes: list[str] = field(default_factory=list)
    coverage_gaps: list[str] = field(default_factory=list)


INITIAL_TREE = [
    StrategyNode(
        id="root",
        hypothesis="Temperature markets have exploitable NWS forecast bias",
        status="active",
        children_ids=["nws_bias", "low_temp"],
        evidence={"n_trades": 0, "brier_score": None, "brier_vs_parent": None,
                  "confidence_p": None, "date_first_tested": None, "date_last_updated": None},
    ),
    StrategyNode(
        id="nws_bias",
        hypothesis="NWS vs consumer app bias creates systematic mispricing",
        status="active",
        parent_id="root",
        children_ids=["continental", "coastal"],
    ),
    StrategyNode(
        id="continental",
        hypothesis="Continental stations (KDEN, KORD, KDFW) have larger biases due to terrain effects",
        status="active",
        parent_id="nws_bias",
        children_ids=["cold_front_bias", "chinook_effect"],
    ),
    StrategyNode(
        id="cold_front_bias",
        hypothesis="Cold front passages at KDEN cause NWS to overshoot high by 3-5°F",
        status="hypothesized",
        parent_id="continental",
    ),
    StrategyNode(
        id="chinook_effect",
        hypothesis="Chinook downslope events at KDEN cause NWS to undershoot high",
        status="hypothesized",
        parent_id="continental",
    ),
    StrategyNode(
        id="coastal",
        hypothesis="Coastal stations (KSFO, KLAX) have smaller bias — marine layer dominates",
        status="hypothesized",
        parent_id="nws_bias",
    ),
    StrategyNode(
        id="low_temp",
        hypothesis="Low temperature markets may also have exploitable bias",
        status="frontier",
        parent_id="root",
        coverage_gaps=["Haven't tested low temp markets at all"],
    ),
]


class StrategyTree:
    def __init__(self, path: str = TREE_PATH):
        self.path = path
        self.nodes: dict[str, StrategyNode] = {}
        self._load()

    def _load(self):
        if os.path.exists(self.path):
            with open(self.path, "r") as f:
                data = json.load(f)
            for node_data in data:
                node = StrategyNode(**node_data)
                self.nodes[node.id] = node
        else:
            for node in INITIAL_TREE:
                self.nodes[node.id] = node
            self._save()

    def _save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w") as f:
            json.dump([asdict(n) for n in self.nodes.values()], f, indent=2)

    def get_node(self, node_id: str) -> Optional[StrategyNode]:
        return self.nodes.get(node_id)

    def add_frontier_node(self, hypothesis: str, parent_id: str, rationale: str = "") -> str:
        """Add a new frontier hypothesis proposed by the reflection engine."""
        node_id = str(uuid.uuid4())[:8]
        node = StrategyNode(
            id=node_id,
            hypothesis=hypothesis,
            status="frontier",
            parent_id=parent_id,
            reflection_notes=[rationale] if rationale else [],
        )
        self.nodes[node_id] = node

        # Link to parent
        parent = self.nodes.get(parent_id)
        if parent:
            parent.children_ids.append(node_id)

        self._save()
        return node_id

    def update_node_status(self, node_id: str, status: str):
        """Update a node's status."""
        node = self.nodes.get(node_id)
        if node:
            node.status = status
            self._save()

    def update_node_evidence(self, node_id: str, evidence: dict):
        """Update a node's evidence dict."""
        node = self.nodes.get(node_id)
        if node:
            node.evidence.update(evidence)
            self._save()

    def add_reflection_note(self, node_id: str, note: str):
        """Add a reflection note to a node."""
        node = self.nodes.get(node_id)
        if node:
            node.reflection_notes.append(note)
            self._save()

    def add_coverage_gaps(self, gaps: list[str]):
        """Add coverage gaps to the root node."""
        root = self.nodes.get("root")
        if root:
            root.coverage_gaps.extend(gaps)
            self._save()

    def to_markdown(self) -> str:
        """Render the tree as markdown for the reflection prompt."""
        lines = []
        self._render_node("root", lines, depth=0)
        return "\n".join(lines)

    def _render_node(self, node_id: str, lines: list, depth: int):
        node = self.nodes.get(node_id)
        if not node:
            return

        indent = "  " * depth
        status_icon = {
            "active": "🔵",
            "validated": "✅",
            "abandoned": "❌",
            "hypothesized": "💭",
            "frontier": "🔮",
        }.get(node.status, "❓")

        brier_str = ""
        if node.evidence.get("brier_score") is not None:
            brier_str = f" [Brier: {node.evidence['brier_score']:.4f}]"

        lines.append(f"{indent}- {status_icon} **{node.hypothesis}**{brier_str} (id: {node.id})")

        if node.coverage_gaps:
            for gap in node.coverage_gaps:
                lines.append(f"{indent}  ⚠️ Gap: {gap}")

        for child_id in node.children_ids:
            self._render_node(child_id, lines, depth + 1)

    def to_dict_list(self) -> list[dict]:
        """Export all nodes as list of dicts for the dashboard."""
        return [asdict(n) for n in self.nodes.values()]
