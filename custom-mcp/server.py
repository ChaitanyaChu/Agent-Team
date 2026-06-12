"""
custom-mcp/server.py

Custom MCP server providing two tools:
  1. submit_for_approval  — approval gate before any live system action
  2. get_tax_categories   — IRS Schedule C tax category lookup

This file already exists in the project — do not modify it.
It is referenced by the Accountant Agent as an MCP server.

To run as a standalone MCP server:
  python custom-mcp/server.py

The server listens on http://localhost:9000 by default.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

# ---------------------------------------------------------------------------
# In-memory approval queue (replace with persistent store in production)
# ---------------------------------------------------------------------------

_approval_queue: list[dict] = []
_approval_counter = 0


def submit_for_approval(
    agent: str,
    action_type: str,
    summary: str,
    payload: dict,
    requires_action: bool = True,
) -> dict:
    """
    Approval gate — queues any action touching a live system.
    Returns immediately; human reviews and approves/rejects asynchronously.

    Parameters
    ----------
    agent          : name of the agent submitting (e.g. "accountant")
    action_type    : what kind of action (e.g. "quickbooks_log", "email_send", "github_commit")
    summary        : one-sentence human-readable description
    payload        : full structured data for the action
    requires_action: True if a human must actively approve before execution
    """
    global _approval_counter
    _approval_counter += 1

    entry = {
        "id": f"APPROVAL-{_approval_counter:04d}",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "agent": agent,
        "action_type": action_type,
        "summary": summary,
        "payload": payload,
        "requires_action": requires_action,
        "status": "pending",
        "approved_by": None,
        "approved_at": None,
    }
    _approval_queue.append(entry)

    print(f"\n{'='*60}")
    print(f"  APPROVAL REQUIRED [{entry['id']}]")
    print(f"  Agent:   {agent}")
    print(f"  Action:  {action_type}")
    print(f"  Summary: {summary}")
    print(f"{'='*60}\n")

    return {
        "approval_id": entry["id"],
        "status": "queued",
        "message": f"Action queued for human approval. ID: {entry['id']}",
    }


# ---------------------------------------------------------------------------
# Tax category lookup
# ---------------------------------------------------------------------------

TAX_CATEGORIES = {
    "contract_labor": {
        "schedule_c_line": "Line 11",
        "qb_code": "6010",
        "description": "Payments to non-employee contractors",
        "triggers_1099": True,
        "threshold": 600,
        "notes": "W-9 required before first payment. 1099-NEC due Jan 31.",
    },
    "office_expense": {
        "schedule_c_line": "Line 18",
        "qb_code": "6020",
        "description": "Office supplies, postage, small equipment",
        "triggers_1099": False,
        "notes": "Keep itemised receipts for amounts > $75.",
    },
    "travel_meals": {
        "schedule_c_line": "Line 24",
        "qb_code": "6030",
        "description": "Business travel and meals (meals 50% only)",
        "triggers_1099": False,
        "notes": "Meals deductible at 50%. Document: date, attendees, business purpose.",
    },
    "software_saas": {
        "schedule_c_line": "Line 22",
        "qb_code": "6040",
        "description": "Software subscriptions, SaaS tools, cloud services",
        "triggers_1099": False,
        "notes": "AWS, GCP, GitHub, Notion, Slack, etc. all go here.",
    },
    "advertising": {
        "schedule_c_line": "Line 8",
        "qb_code": "6050",
        "description": "Digital ads, print, sponsorships, promotions",
        "triggers_1099": False,
        "notes": "Google Ads, Meta Ads, LinkedIn, trade show fees.",
    },
    "utilities_hosting": {
        "schedule_c_line": "Line 25",
        "qb_code": "6060",
        "description": "Internet, phone, server hosting, electricity",
        "triggers_1099": False,
        "notes": "Deduct business-use % only if mixed personal/business.",
    },
    "legal_professional": {
        "schedule_c_line": "Line 17",
        "qb_code": "6070",
        "description": "Attorneys, CPAs, business consultants",
        "triggers_1099": True,
        "threshold": 600,
        "notes": "Attorneys: 1099-NEC required even if incorporated.",
    },
    "insurance": {
        "schedule_c_line": "Line 15",
        "qb_code": "6080",
        "description": "Business liability, E&O, commercial auto",
        "triggers_1099": False,
        "notes": "Health insurance goes on Schedule 1, not Schedule C.",
    },
    "other_expenses": {
        "schedule_c_line": "Line 22",
        "qb_code": "6099",
        "description": "Catch-all for business expenses not listed above",
        "triggers_1099": False,
        "notes": "Always add a descriptive note for catch-all entries.",
    },
}


def get_tax_categories(
    query: str | None = None,
    category_key: str | None = None,
) -> dict:
    """
    Look up IRS Schedule C tax category information.

    Parameters
    ----------
    query        : free-text search (e.g. "contractor", "meals", "software")
    category_key : exact key lookup (e.g. "contract_labor", "software_saas")
    """
    if category_key and category_key in TAX_CATEGORIES:
        return {"category": category_key, "data": TAX_CATEGORIES[category_key]}

    if query:
        q = query.lower()
        matches = {}
        for key, data in TAX_CATEGORIES.items():
            searchable = " ".join([
                key,
                data.get("description", ""),
                data.get("notes", ""),
            ]).lower()
            if q in searchable:
                matches[key] = data
        return {"query": query, "matches": matches}

    # Return all categories
    return {"all_categories": TAX_CATEGORIES}


# ---------------------------------------------------------------------------
# Minimal HTTP server for MCP protocol
# ---------------------------------------------------------------------------

class MCPHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):  # suppress default access logs
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        try:
            request = json.loads(body)
        except json.JSONDecodeError:
            self._respond(400, {"error": "Invalid JSON"})
            return

        tool = request.get("tool")
        params = request.get("params", {})

        if tool == "submit_for_approval":
            result = submit_for_approval(**params)
        elif tool == "get_tax_categories":
            result = get_tax_categories(**params)
        elif tool == "list_pending_approvals":
            result = {"pending": [e for e in _approval_queue if e["status"] == "pending"]}
        elif tool == "approve":
            approval_id = params.get("id")
            entry = next((e for e in _approval_queue if e["id"] == approval_id), None)
            if entry:
                entry["status"] = "approved"
                entry["approved_by"] = params.get("approved_by", "human")
                entry["approved_at"] = datetime.utcnow().isoformat() + "Z"
                result = {"approved": True, "id": approval_id}
            else:
                result = {"error": f"Approval ID {approval_id} not found"}
        elif tool == "reject":
            approval_id = params.get("id")
            entry = next((e for e in _approval_queue if e["id"] == approval_id), None)
            if entry:
                entry["status"] = "rejected"
                entry["rejected_reason"] = params.get("reason", "")
                result = {"rejected": True, "id": approval_id}
            else:
                result = {"error": f"Approval ID {approval_id} not found"}
        else:
            result = {"error": f"Unknown tool: {tool}"}

        self._respond(200, result)

    def _respond(self, status: int, data: dict):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)


def run_server(port: int = 9000):
    server = HTTPServer(("localhost", port), MCPHandler)
    print(f"Custom MCP server running on http://localhost:{port}")
    print("Tools: submit_for_approval, get_tax_categories, list_pending_approvals, approve, reject")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMCP server stopped.")


if __name__ == "__main__":
    run_server()
