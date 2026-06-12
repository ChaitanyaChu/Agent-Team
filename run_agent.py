#!/usr/bin/env python3
"""
run_agent.py — Single-agent fallback entry point.

Kept for backward compatibility. For full team orchestration use run_team.py.

Usage:
  python run_agent.py accountant "Scan Gmail receipts"
  python run_agent.py tax "Calculate Q2 estimated tax"
  python run_agent.py pm "Prioritise the backlog"
  python run_agent.py marketing "Draft welcome email campaign"
  python run_agent.py developer "Review PR #42"
  python run_agent.py manager "Prepare Q2 summary"
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv()


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)

    agent_name = sys.argv[1].lower()
    task       = " ".join(sys.argv[2:])

    agent_map = {
        "accountant": ("agents.accountant", "AccountantAgent"),
        "tax":        ("agents.tax",        "TaxAgent"),
        "pm":         ("agents.pm",         "PMAgent"),
        "marketing":  ("agents.marketing",  "MarketingAgent"),
        "developer":  ("agents.developer",  "DeveloperAgent"),
        "manager":    ("agents.manager",    "ManagerAgent"),
    }

    if agent_name not in agent_map:
        print(f"Unknown agent: {agent_name}")
        print(f"Choose from: {', '.join(agent_map)}")
        sys.exit(1)

    module_path, class_name = agent_map[agent_name]
    module = __import__(module_path, fromlist=[class_name])
    agent  = getattr(module, class_name)()

    print(f"\nRunning {class_name} on task: {task}\n")
    result = agent.run(task)

    print(f"\n{'='*60}")
    print(f"Output:\n{result.get('output', '')}")
    print(f"Confidence: {result.get('confidence', 0)}%")
    if result.get("flags"):
        print(f"Flags: {result['flags']}")
    if result.get("error"):
        print(f"Error: {result['error']}")
    print("="*60)


if __name__ == "__main__":
    main()
