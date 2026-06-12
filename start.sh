#!/usr/bin/env bash
# start.sh — Start all 6 agent HTTP servers then run run_team.py
# Usage:
#   ./start.sh                                    # scheduled mode
#   ./start.sh "Prepare Q2 financial summary"     # one-shot task
#   ./start.sh --agent accountant "Scan receipts" # single agent
#   ./start.sh --servers-only                      # just start servers, no task

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# ── Check .env ──────────────────────────────────────────────────────────────
if [ ! -f ".env" ]; then
  echo "⚠️  .env not found. Copy .env.example → .env and fill in your values."
  exit 1
fi

if ! grep -q "ANTHROPIC_API_KEY=sk-ant-" .env 2>/dev/null; then
  echo "⚠️  ANTHROPIC_API_KEY not set in .env"
  exit 1
fi

# ── Start agent HTTP servers ────────────────────────────────────────────────
echo ""
echo "════════════════════════════════════════════════════════════════"
echo "  Starting agent HTTP servers"
echo "════════════════════════════════════════════════════════════════"

# Agent server launcher function
start_agent_server() {
  local name=$1
  local port=$2
  local script="scripts/agent_server.py"

  if lsof -ti:$port > /dev/null 2>&1; then
    echo "  ✓  $name already running on port $port"
  else
    AGENT_NAME="$name" AGENT_PORT="$port" \
      python3 "$script" --agent "$name" --port "$port" &
    echo "  ▶  $name started on port $port (PID $!)"
    sleep 0.3
  fi
}

# Create agent server script if it doesn't exist yet
if [ ! -f "scripts/agent_server.py" ]; then
  cat > scripts/agent_server.py << 'PYEOF'
#!/usr/bin/env python3
"""
scripts/agent_server.py
Minimal FastAPI server that wraps any agent for A2A HTTP calls.
Started by start.sh for each agent.
"""
import argparse
import sys
import os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from dotenv import load_dotenv
load_dotenv()

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel

parser = argparse.ArgumentParser()
parser.add_argument("--agent", required=True)
parser.add_argument("--port",  type=int, required=True)
args = parser.parse_args()

app = FastAPI(title=f"{args.agent} Agent Server")

AGENT_MAP = {
    "manager":    ("agents.manager",    "ManagerAgent"),
    "accountant": ("agents.accountant", "AccountantAgent"),
    "tax":        ("agents.tax",        "TaxAgent"),
    "pm":         ("agents.pm",         "PMAgent"),
    "marketing":  ("agents.marketing",  "MarketingAgent"),
    "developer":  ("agents.developer",  "DeveloperAgent"),
}

class RunRequest(BaseModel):
    task: str
    input: dict = {}
    caller: str = "external"

@app.post("/run")
def run(req: RunRequest):
    module_path, class_name = AGENT_MAP[args.agent]
    mod    = __import__(module_path, fromlist=[class_name])
    agent  = getattr(mod, class_name)()
    result = agent.run(req.task, context=req.input)
    return result

@app.get("/health")
def health():
    return {"agent": args.agent, "port": args.port, "status": "ok"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=args.port, log_level="warning")
PYEOF
  chmod +x scripts/agent_server.py
fi

start_agent_server "manager"    8000
start_agent_server "accountant" 8001
start_agent_server "tax"        8002
start_agent_server "pm"         8003
start_agent_server "marketing"  8004
start_agent_server "developer"  8005

echo ""
echo "  All servers started. Waiting 2s for startup…"
sleep 2

# ── Start custom MCP server ─────────────────────────────────────────────────
if lsof -ti:9000 > /dev/null 2>&1; then
  echo "  ✓  Custom MCP server already running on port 9000"
else
  python3 custom-mcp/server.py &
  echo "  ▶  Custom MCP server started on port 9000 (PID $!)"
fi

# ── Start UI dashboard server ───────────────────────────────────────────────
if lsof -ti:8080 > /dev/null 2>&1; then
  echo "  ✓  UI dashboard already running on port 8080"
else
  python3 ui/server.py &
  echo "  ▶  UI dashboard started on port 8080 (PID $!)"
  echo "  →  Open http://localhost:8080 in your browser"
fi

# ── Run task or scheduled mode ───────────────────────────────────────────────
if [ "${1:-}" = "--servers-only" ]; then
  echo ""
  echo "  Servers running. Run tasks with:"
  echo "  python run_team.py \"Your task here\""
  wait
elif [ "${1:-}" = "--agent" ]; then
  # Single agent mode: ./start.sh --agent accountant "task"
  echo ""
  python3 run_team.py --agent "${2}" "${3:-run}"
else
  echo ""
  python3 run_team.py ${1:+"$@"}
fi
