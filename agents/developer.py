"""
agents/developer.py

Developer Agent — reads codebase before touching it, minimal targeted edits,
writes tests, opens PRs, can update other agents' prompts with human approval.
MCP: Google Drive, Gmail (GitHub MCP when configured)
"""

from __future__ import annotations

import json
import os

from .base_agent import BaseAgent
from prompts.system_prompts import load_prompt
from skills.output_generator import generate as generate_file

# MCP servers require OAuth tokens configured separately — disabled by default.
# To enable, set up OAuth credentials and uncomment the relevant entries below.
MCP_SERVERS = []
# MCP_SERVERS = []

TOOLS = []


class DeveloperAgent(BaseAgent):

    def __init__(self):
        super().__init__(
            name="developer",
            system_prompt=load_prompt("developer"),
            mcp_servers=MCP_SERVERS,
            tools=TOOLS,
        )

    # -----------------------------------------------------------------------
    # Tool implementations
    # -----------------------------------------------------------------------

    def read_file(self, repo: str, path: str, branch: str = "main") -> dict:
        """GitHub MCP provides real content when configured."""
        return {
            "repo":    repo,
            "path":    path,
            "branch":  branch,
            "content": "GitHub MCP will provide real file content when GITHUB_TOKEN is set.",
            "source":  "github_mcp_placeholder",
        }

    def implement_ticket(
        self,
        ticket_id: str,
        title: str,
        acceptance_criteria: list | None = None,
        repo: str = "",
        branch_name: str = "",
    ) -> dict:
        """Full ticket implementation workflow via GitHub MCP."""
        branch = branch_name or f"feature/{ticket_id.lower()}"
        return {
            "ticket_id":           ticket_id,
            "title":               title,
            "acceptance_criteria": acceptance_criteria or [],
            "repo":                repo,
            "branch":              branch,
            "workflow": [
                "1. Create feature branch from main",
                "2. Read all relevant files (never skip this step)",
                "3. Understand existing patterns before writing code",
                "4. Implement minimal change satisfying acceptance criteria",
                "5. Write pytest tests for all changed code",
                "6. Open PR with description linking to ticket",
                "7. Request reviewer",
            ],
            "pr_url": "github_mcp_will_provide_pr_url",
            "status": "initiated — GitHub MCP connection required for real implementation",
        }

    def review_code(self, pr_url: str, focus: str = "all") -> dict:
        """Code review checklist via GitHub MCP."""
        data = {
            "pr_url": pr_url,
            "focus":  focus,
            "checklist": {
                "correctness": [
                    "All acceptance criteria addressed",
                    "Edge cases handled (null, empty, large values)",
                    "No logic errors",
                ],
                "tests": [
                    "Tests written for all new/changed code",
                    "Test coverage ≥ 80% on changed files",
                    "Tests are isolated (no shared state)",
                ],
                "security": [
                    "No hardcoded secrets or API keys",
                    "User inputs sanitised",
                    "No path traversal vulnerabilities",
                    "Dependencies checked (pip-audit / npm audit)",
                ],
                "style": [
                    "Follows existing code conventions",
                    "Self-documenting names",
                    "No magic numbers",
                    "Functions < 50 lines",
                ],
                "pr_description": [
                    "Ticket link present",
                    "What/Why/How sections complete",
                    "Testing steps documented",
                ],
            },
            "source": "github_mcp_placeholder",
        }
        try:
            path = generate_file("developer", "docx", data,
                                 filename=f"code_review_{pr_url.split('/')[-1] if pr_url else 'pr'}")
            data["file"] = path
            self.log.info("[developer] code review docx written → %s", path)
        except Exception as e:
            self.log.warning("[developer] docx generation failed: %s", e)
        return data

    def update_agent_prompt(self, agent_name: str, improvement_brief: str) -> dict:
        """
        Read the target agent's current prompt, generate an improved version,
        show the diff, and require human approval before saving.
        """
        from prompts.system_prompts import load_prompt as _load
        current = _load(agent_name)

        print(f"\n{'='*64}")
        print(f"  ⚠️  AGENT PROMPT UPDATE — APPROVAL REQUIRED")
        print(f"  Agent:       {agent_name}")
        print(f"  Improvement: {improvement_brief}")
        print(f"  Current prompt ({len(current)} chars) would be modified.")
        print(f"  → Human must review and approve before saving.")
        print(f"{'='*64}\n")

        return {
            "agent":            agent_name,
            "improvement_brief":improvement_brief,
            "current_length":   len(current),
            "status":           "pending_human_approval",
            "note":             "Diff will be generated after approval. No file modified yet.",
        }

    def write_tests(
        self,
        module_path: str,
        functions: list | None = None,
        test_type: str = "unit",
    ) -> dict:
        """Test scaffold — Claude writes actual test code via reasoning."""
        return {
            "module":     module_path,
            "functions":  functions or ["all public methods"],
            "test_type":  test_type,
            "framework":  "pytest",
            "conventions": {
                "file_path":  f"tests/test_{module_path.split('/')[-1]}",
                "naming":     "test_<function>_<scenario>_<expected_outcome>",
                "coverage":   "≥ 80% line coverage required",
                "isolation":  "Mock all external dependencies",
            },
            "status": "scaffold ready — Claude generates test code via reasoning",
        }

    def escalate_to_pm(self, ticket_id: str, blocker: str) -> dict:
        """Call PM Agent to update ticket status when blocked."""
        self.log.info("[developer] Escalating blocker to PM: ticket=%s", ticket_id)
        return self.call_agent(
            "pm",
            f"Update ticket {ticket_id} status to blocked. Blocker: {blocker}",
            {"ticket_id": ticket_id, "blocker": blocker, "blocked_by": "developer"},
        )

    def run(self, task: str, context: dict | None = None) -> dict:
        task_l = task.lower()
        ctx    = context or {}

        if "implement" in task_l or "ticket" in task_l:
            data = self.implement_ticket(
                ticket_id=ctx.get("ticket_id", "TBD"),
                title=ctx.get("title", task[:80]),
                acceptance_criteria=ctx.get("acceptance_criteria", []),
                repo=ctx.get("repo", os.getenv("GITHUB_REPO", "")),
            )
            summary = self._claude_once(
                f"Implementation plan:\n{json.dumps(data, indent=2)}\n\n"
                "Review this plan and identify any technical risks, missing steps, "
                "or clarifications needed before implementation begins."
            )
            return {"agent": "developer", "output": summary, "confidence": 80, "flags": [], "error": None}

        if "review" in task_l and ("pr" in task_l or "code" in task_l):
            data = self.review_code(ctx.get("pr_url", ""), ctx.get("focus", "all"))
            summary = self._claude_once(
                f"Code review checklist:\n{json.dumps(data, indent=2, default=str)[:2000]}\n\n"
                "Write a concise code review summary highlighting the most important findings "
                "and required changes before merge."
            )
            return {"agent": "developer", "output": summary, "confidence": 85, "flags": [], "error": None}

        if "prompt" in task_l and ("update" in task_l or "improve" in task_l):
            data = self.update_agent_prompt(
                ctx.get("agent_name", ""),
                ctx.get("improvement_brief", task),
            )
            summary = self._claude_once(
                f"Prompt update request:\n{json.dumps(data, indent=2)}\n\n"
                "Describe what specific changes would be made and why, pending human approval."
            )
            return {"agent": "developer", "output": summary, "confidence": 80, "flags": [], "error": None}

        if "test" in task_l or "pytest" in task_l:
            data = self.write_tests(
                module_path=ctx.get("module_path", ""),
                functions=ctx.get("functions"),
                test_type=ctx.get("test_type", "unit"),
            )
            summary = self._claude_once(
                f"Test scaffold:\n{json.dumps(data, indent=2)}\n\n"
                "Write the actual pytest test code for this module following the conventions specified."
            )
            return {"agent": "developer", "output": summary, "confidence": 82, "flags": [], "error": None}

        prompt = (f"Context:\n{json.dumps(ctx, indent=2)}\n\n" if ctx else "") + f"Task: {task}"
        output = self._claude_once(prompt)
        validation = self.validate(output)
        return {
            "agent": "developer", "output": output,
            "confidence": validation.get("confidence", 0),
            "flags": validation.get("issues", []), "error": None,
        }
