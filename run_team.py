#!/usr/bin/env python3
"""
run_team.py

Entry point for the Claude Agent Team.

Usage:
  python run_team.py "Prepare Q2 financial summary"   # one-shot
  python run_team.py                                    # scheduled mode
  python run_team.py --agent accountant "Scan receipts" # single agent
  python run_team.py --schedule                         # force scheduled mode

Colour key:
  MAGENTA  = Manager
  BLUE     = Accountant
  GREEN    = Tax
  CYAN     = PM
  YELLOW   = Marketing
  RED      = Developer
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

# Project root on path
sys.path.insert(0, str(Path(__file__).parent))

from dotenv import load_dotenv
load_dotenv()

# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------

R   = "\033[0m"   # reset
B   = "\033[1m"   # bold
DIM = "\033[2m"

AGENT_COLOURS = {
    "manager":    "\033[95m",  # magenta
    "accountant": "\033[94m",  # blue
    "tax":        "\033[92m",  # green
    "pm":         "\033[96m",  # cyan
    "marketing":  "\033[93m",  # yellow
    "developer":  "\033[91m",  # red
}

def colour(agent: str, text: str) -> str:
    c = AGENT_COLOURS.get(agent, "")
    return f"{c}{text}{R}"

def banner(text: str) -> str:
    return f"\n{B}{'═'*66}{R}\n{B}  {text}{R}\n{B}{'═'*66}{R}"

def section(text: str) -> str:
    return f"\n{DIM}{'─'*66}{R}\n  {text}\n{DIM}{'─'*66}{R}"

# ---------------------------------------------------------------------------
# Root logger — brief, no duplicate handlers
# ---------------------------------------------------------------------------

logging.basicConfig(
    stream=sys.stdout,
    level=logging.WARNING,  # suppress library noise; agents use their own colour loggers
    format="%(message)s",
)
log = logging.getLogger("run_team")
log.setLevel(logging.INFO)

# ---------------------------------------------------------------------------
# Skill injection
# ---------------------------------------------------------------------------

SKILLS_DIR = Path(__file__).parent / "skills"
SKILL_MAP = {
    "accountant": "finance.md",
    "tax":        "tax.md",
    "pm":         "pm.md",
    "marketing":  "marketing.md",
    "developer":  "developer.md",
}

def verify_skills():
    """Check all skills files exist and are non-empty."""
    missing = []
    for agent, fname in SKILL_MAP.items():
        p = SKILLS_DIR / fname
        if not p.exists() or p.stat().st_size == 0:
            missing.append(str(p))
    if missing:
        print(f"  ⚠️  Missing skill files: {missing}")
    else:
        print(f"  ✓  All 5 skill files loaded")


# ---------------------------------------------------------------------------
# Graceful shutdown
# ---------------------------------------------------------------------------

_shutdown = False

def _sigint(sig, frame):
    global _shutdown
    print(f"\n\n{B}Team shutting down gracefully…{R}")
    _shutdown = True

signal.signal(signal.SIGINT, _sigint)


# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------

def preflight() -> bool:
    ok = True
    print(section("Pre-flight checks"))

    # API key
    if not os.getenv("ANTHROPIC_API_KEY"):
        print("  ✗  ANTHROPIC_API_KEY not set in .env")
        ok = False
    else:
        print("  ✓  ANTHROPIC_API_KEY present")

    # registry.json
    reg = Path(__file__).parent / "registry.json"
    if not reg.exists():
        print("  ✗  registry.json not found")
        ok = False
    else:
        print("  ✓  registry.json found")

    # Skills
    verify_skills()

    # Company name
    company = os.getenv("COMPANY_NAME", "[COMPANY NAME]")
    if company == "[COMPANY NAME]":
        print("  ⚠️  COMPANY_NAME not set in .env — using placeholder")
    else:
        print(f"  ✓  Company: {company}")

    return ok


# ---------------------------------------------------------------------------
# Pretty-print result
# ---------------------------------------------------------------------------

def print_result(result: dict):
    print(section("FINAL AGGREGATED RESULT"))

    if result.get("error"):
        print(f"  ❌  {result['error']}")
        return

    output = result.get("output", "")
    conf   = result.get("confidence", "?")
    flags  = result.get("flags", [])

    # Try to pretty-print as JSON if it is JSON
    try:
        parsed = json.loads(output) if isinstance(output, str) else output
        print(json.dumps(parsed, indent=2))
    except (json.JSONDecodeError, TypeError):
        print(output)

    print(f"\n  Confidence:  {conf}%")
    if flags:
        print(f"  Flags:")
        for f in flags:
            print(f"    • {f}")

    # Per-agent breakdown
    per_agent = result.get("per_agent", {})
    if per_agent:
        print(section("PER-AGENT OUTPUTS"))
        for agent, r in per_agent.items():
            c = AGENT_COLOURS.get(agent, "")
            out = r.get("output", r.get("error", "No output"))[:400]
            print(f"\n  {c}[{agent.upper()}]{R}\n  {out}")


# ---------------------------------------------------------------------------
# Core task runner
# ---------------------------------------------------------------------------

def run_task(task: str, single_agent: str | None = None) -> dict:
    print(banner(f"CLAUDE AGENT TEAM  —  {datetime.now():%Y-%m-%d %H:%M:%S}"))
    print(f"\n  Task: {B}{task}{R}\n")

    if not preflight():
        print("\n  ❌  Pre-flight failed — check .env and try again.")
        return {"error": "Pre-flight failed", "output": "", "confidence": 0, "flags": []}

    # Single-agent mode
    if single_agent:
        print(colour(single_agent, f"\n  Running single agent: {single_agent}"))
        return _run_single_agent(single_agent, task)

    # Full team via Manager
    print(colour("manager", "\n  Initialising Manager Agent…"))
    from agents.manager import ManagerAgent
    manager = ManagerAgent()

    # Plan
    print(colour("manager", "  Planning sub-tasks…"))
    subtasks = manager.plan(task)
    print(section("PLAN"))
    if isinstance(subtasks, list):
        for i, st in enumerate(subtasks, 1):
            agent   = st.get("agent", "?")
            sub     = st.get("task", "")[:80]
            parallel= "‖ parallel" if st.get("parallel") else "→ sequential"
            deps    = st.get("depends_on", [])
            dep_str = f"  (after {deps})" if deps else ""
            print(colour(agent, f"  {i}. [{agent}] {parallel}  {sub}{dep_str}"))
    else:
        print(f"  {subtasks}")

    # Execute
    print(colour("manager", "\n  Executing…"))
    result = manager.run(task)

    print_result(result)
    print(banner("DONE"))
    return result


def _run_single_agent(agent_name: str, task: str) -> dict:
    """Single-agent fallback — skips Manager orchestration."""
    agent_map = {
        "accountant": lambda: __import__("agents.accountant", fromlist=["AccountantAgent"]).AccountantAgent(),
        "tax":        lambda: __import__("agents.tax",        fromlist=["TaxAgent"]).TaxAgent(),
        "pm":         lambda: __import__("agents.pm",         fromlist=["PMAgent"]).PMAgent(),
        "marketing":  lambda: __import__("agents.marketing",  fromlist=["MarketingAgent"]).MarketingAgent(),
        "developer":  lambda: __import__("agents.developer",  fromlist=["DeveloperAgent"]).DeveloperAgent(),
        "manager":    lambda: __import__("agents.manager",    fromlist=["ManagerAgent"]).ManagerAgent(),
    }
    factory = agent_map.get(agent_name)
    if not factory:
        print(f"  ✗  Unknown agent: {agent_name}")
        return {"error": f"Unknown agent: {agent_name}", "output": "", "confidence": 0, "flags": []}

    agent  = factory()
    result = agent.run(task)
    print_result(result)
    return result


# ---------------------------------------------------------------------------
# Scheduled mode
# ---------------------------------------------------------------------------

POLL_SECONDS = 300  # 5 minutes

def run_scheduled():
    print(banner("SCHEDULED MODE"))
    print(f"  Polling Google Sheets task inbox every {POLL_SECONDS // 60} min.")
    print(f"  TASK_INBOX_SHEET_ID = {os.getenv('TASK_INBOX_SHEET_ID', 'not set')}")
    print("  Press Ctrl+C to stop.\n")

    from agents.manager import ManagerAgent
    manager = ManagerAgent()

    while not _shutdown:
        log.debug("Polling task inbox…")
        tasks = manager.fetch_tasks_from_sheet()

        if tasks:
            for task in tasks:
                if _shutdown:
                    break
                print(colour("manager", f"\n  📥 Inbox task: {task[:80]}"))
                run_task(task)
        else:
            print(f"  {DIM}{datetime.now():%H:%M:%S}  No pending tasks.{R}", end="\r")

        for _ in range(POLL_SECONDS):
            if _shutdown:
                break
            time.sleep(1)

    print(f"\n{B}Team shut down.{R}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        prog="run_team.py",
        description="Run the Claude Agent Team.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run_team.py "Prepare Q2 financial summary"
  python run_team.py "Launch new product — plan first 90 days"
  python run_team.py --agent accountant "Scan Gmail receipts"
  python run_team.py --agent tax "Calculate Q3 estimated tax"
  python run_team.py --schedule
        """,
    )
    parser.add_argument("task",    nargs="?",   help="Task to run")
    parser.add_argument("--agent", metavar="AGENT",
                        choices=["manager","accountant","tax","pm","marketing","developer"],
                        help="Run a single agent instead of the full team")
    parser.add_argument("--schedule", action="store_true",
                        help="Run in scheduled mode (polls Sheets every 5 min)")
    parser.add_argument("--no-colour", action="store_true",
                        help="Disable colour output")

    args = parser.parse_args()

    if args.no_colour:
        # Strip ANSI codes
        for k in AGENT_COLOURS:
            AGENT_COLOURS[k] = ""

    if args.schedule or not args.task:
        run_scheduled()
    else:
        result = run_task(args.task, single_agent=args.agent)
        sys.exit(0 if not result.get("error") else 1)


if __name__ == "__main__":
    main()
