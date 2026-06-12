"""
ui/server.py — FastAPI dashboard backend.
Serves ui/index.html and exposes /api/run, /api/status, /api/approve.
Run with:  python ui/server.py   (or via start.sh)
"""
from __future__ import annotations

import logging
import os
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

# Allow imports from project root
sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv(Path(__file__).parent.parent / ".env")

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import uvicorn

app = FastAPI(title="Agent Team Dashboard")

# ---------------------------------------------------------------------------
# Shared state (updated by the background run thread)
# ---------------------------------------------------------------------------

STATE: dict[str, Any] = {
    "running": False,
    "agents": {
        "manager":    {"status": "idle", "output": "", "progress": 0},
        "accountant": {"status": "idle", "output": "", "progress": 0},
        "tax":        {"status": "idle", "output": "", "progress": 0},
        "pm":         {"status": "idle", "output": "", "progress": 0},
        "marketing":  {"status": "idle", "output": "", "progress": 0},
        "developer":  {"status": "idle", "output": "", "progress": 0},
    },
    "log":              [],
    "pending_approval": None,
    "files":            [],
}
_LOCK = threading.Lock()


def _add_log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    with _LOCK:
        STATE["log"].append(f"[{ts}] {msg}")
        if len(STATE["log"]) > 500:
            STATE["log"] = STATE["log"][-500:]


# ---------------------------------------------------------------------------
# Log handler — forwards every INFO+ log record to the activity feed
# ---------------------------------------------------------------------------

class _UILogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            _add_log(self.format(record))
        except Exception:
            pass


_ui_handler = _UILogHandler()
_ui_handler.setFormatter(logging.Formatter("%(message)s"))
_ui_handler.setLevel(logging.INFO)
logging.getLogger().addHandler(_ui_handler)
logging.getLogger().setLevel(logging.INFO)


# ---------------------------------------------------------------------------
# Instrumented manager wrapper
# ---------------------------------------------------------------------------

class _UIManager:
    """Wraps ManagerAgent and updates STATE as agents run."""

    def __init__(self) -> None:
        from agents.manager import ManagerAgent
        self._mgr = ManagerAgent()
        self._patch_call_agent()
        self._patch_submit_for_approval()

    def _patch_call_agent(self) -> None:
        original = self._mgr._call_agent_with_fallback

        def tracked(agent_name: str, task: str, context: dict | None) -> dict:
            with _LOCK:
                STATE["agents"][agent_name]["status"]   = "thinking"
                STATE["agents"][agent_name]["progress"] = 30
            _add_log(f"[manager → {agent_name}] {task[:80]}")
            try:
                result = original(agent_name, task, context)
                with _LOCK:
                    err = result.get("error")
                    STATE["agents"][agent_name]["status"]   = "error" if err else "done"
                    STATE["agents"][agent_name]["progress"] = 100
                    STATE["agents"][agent_name]["output"]   = result.get("output", "")
                _add_log(f"[{agent_name}] {'error: ' + err if err else 'done'}")
                return result
            except Exception as exc:
                with _LOCK:
                    STATE["agents"][agent_name]["status"] = "error"
                _add_log(f"[{agent_name}] exception: {exc}")
                raise

        self._mgr._call_agent_with_fallback = tracked

    def _patch_submit_for_approval(self) -> None:
        original = self._mgr.submit_for_approval

        def tracked(summary: str, full_output: dict, requires_action: bool = True) -> dict:
            result = original(summary, full_output, requires_action)
            with _LOCK:
                STATE["pending_approval"] = {
                    "id":          result["approval_id"],
                    "summary":     summary,
                    "full_output": full_output,
                }
            _add_log(f"[manager] approval requested: {result['approval_id']}")
            return result

        self._mgr.submit_for_approval = tracked

    def run(self, task: str) -> dict:
        with _LOCK:
            STATE["agents"]["manager"]["status"]   = "thinking"
            STATE["agents"]["manager"]["progress"] = 10
        _add_log(f"[manager] starting: {task[:100]}")
        try:
            result = self._mgr.run(task)
            with _LOCK:
                STATE["agents"]["manager"]["status"]   = "done"
                STATE["agents"]["manager"]["progress"] = 100
                STATE["agents"]["manager"]["output"]   = result.get("output", "")
                for f in result.get("generated_files", []):
                    if f not in STATE["files"]:
                        STATE["files"].append(f)
            _add_log("[manager] run complete")
            return result
        except Exception as exc:
            with _LOCK:
                STATE["agents"]["manager"]["status"] = "error"
            _add_log(f"[manager] fatal error: {exc}")
            raise
        finally:
            with _LOCK:
                STATE["running"] = False


# ---------------------------------------------------------------------------
# Background task runner
# ---------------------------------------------------------------------------

def _run_background(task: str) -> None:
    try:
        _UIManager().run(task)
    except Exception as exc:
        _add_log(f"[server] background task failed: {exc}")
    finally:
        with _LOCK:
            STATE["running"] = False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (Path(__file__).parent / "index.html").read_text()


class RunRequest(BaseModel):
    task: str


@app.post("/api/run")
def api_run(req: RunRequest) -> dict:
    with _LOCK:
        if STATE["running"]:
            return {"error": "A task is already running"}
        # Reset state for new run
        STATE["running"]          = True
        STATE["log"]              = []
        STATE["pending_approval"] = None
        STATE["files"]            = []
        for name in STATE["agents"]:
            STATE["agents"][name] = {"status": "idle", "output": "", "progress": 0}

    threading.Thread(target=_run_background, args=(req.task,), daemon=True).start()
    return {"started": True}


@app.get("/api/status")
def api_status() -> dict:
    with _LOCK:
        return {
            "running":          STATE["running"],
            "agents":           {k: dict(v) for k, v in STATE["agents"].items()},
            "log":              STATE["log"][-100:],
            "pending_approval": STATE["pending_approval"],
            "files":            list(STATE["files"]),
        }


class ApproveRequest(BaseModel):
    approved: bool


@app.post("/api/approve")
def api_approve(req: ApproveRequest) -> dict:
    with _LOCK:
        if not STATE["pending_approval"]:
            return {"error": "No pending approval"}
        approval_id             = STATE["pending_approval"]["id"]
        STATE["pending_approval"] = None

    verdict = "APPROVED" if req.approved else "REJECTED"
    _add_log(f"[human] {approval_id} {verdict}")
    return {"ok": True, "approved": req.approved, "approval_id": approval_id}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8080, log_level="info")
