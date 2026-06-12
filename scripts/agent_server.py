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
