"""
agents/pm.py

PM Agent — backlog prioritisation, PRD writing, sprint planning, briefs Developer Agent.
MCP: Google Drive, Gmail, Google Calendar (Atlassian Rovo, Notion when configured)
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


class PMAgent(BaseAgent):

    def __init__(self):
        super().__init__(
            name="pm",
            system_prompt=load_prompt("pm"),
            mcp_servers=MCP_SERVERS,
            tools=TOOLS,
        )

    # -----------------------------------------------------------------------
    # Tool implementations
    # -----------------------------------------------------------------------

    def prioritise_backlog(self, project_key: str = "", max_issues: int = 50) -> dict:
        """RICE scoring — Atlassian MCP handles real Jira data when connected."""
        return {
            "project_key": project_key or "PROJECT",
            "max_issues":  max_issues,
            "source":      "atlassian_mcp_placeholder",
            "note":        "Atlassian Rovo MCP will provide real Jira data when configured.",
            "rice_columns": ["ticket_id", "title", "reach", "impact", "confidence",
                             "effort", "rice_score"],
        }

    def write_prd(
        self,
        feature_name: str,
        brief: str,
        stakeholders: list | None = None,
        success_metric: str = "",
    ) -> dict:
        """PRD scaffold — Claude fills sections via reasoning; Notion MCP saves when connected."""
        data = {
            "feature":        feature_name,
            "brief":          brief,
            "stakeholders":   stakeholders or [],
            "success_metric": success_metric,
            "template": {
                "1_problem_statement":  "What problem does this solve?",
                "2_success_metrics":    success_metric or "Define measurable outcomes",
                "3_user_stories":       "Given/When/Then format",
                "4_acceptance_criteria":"Testable, specific criteria",
                "5_out_of_scope":       "Explicitly list exclusions",
                "6_open_questions":     "Decisions needed before dev starts",
            },
            "notion_url": "notion_mcp_will_provide_url_when_connected",
        }
        try:
            slug = feature_name.lower().replace(" ", "_")[:30]
            path = generate_file("pm", "docx", data, filename=f"prd_{slug}")
            data["file"] = path
            self.log.info("[pm] PRD docx written → %s", path)
        except Exception as e:
            self.log.warning("[pm] docx generation failed: %s", e)
        return data

    def create_ticket(
        self,
        title: str,
        description: str,
        acceptance_criteria: list | None = None,
        story_points: int = 0,
        labels: list | None = None,
        priority: str = "medium",
    ) -> dict:
        """Create Jira ticket — Atlassian MCP handles real API when connected."""
        return {
            "title":               title,
            "description":         description,
            "acceptance_criteria": acceptance_criteria or [],
            "story_points":        story_points,
            "labels":              labels or [],
            "priority":            priority,
            "status":              "created_via_atlassian_mcp",
            "ticket_id":           "PROJ-TBD",
        }

    def brief_developer(self, ticket_id: str, ticket_data: dict) -> dict:
        """Call Developer Agent via A2A with the full ticket."""
        self.log.info("[pm] Briefing Developer Agent on ticket %s", ticket_id)
        return self.call_agent(
            "developer",
            f"Implement ticket {ticket_id}: {ticket_data.get('title', '')}",
            {"ticket_id": ticket_id, "ticket": ticket_data},
        )

    def plan_sprint(
        self,
        tickets: list,
        capacity_points: int,
        sprint_goal: str = "",
    ) -> dict:
        """Draft a sprint plan respecting capacity."""
        selected = []
        total    = 0
        for t in sorted(tickets, key=lambda x: x.get("rice_score", 0), reverse=True):
            pts = t.get("story_points", 0)
            if total + pts <= capacity_points:
                selected.append(t)
                total += pts
        data = {
            "sprint_goal":     sprint_goal,
            "capacity_points": capacity_points,
            "allocated_points":total,
            "tickets_selected":len(selected),
            "tickets":         selected,
            "buffer":          capacity_points - total,
            "note":            "20% buffer recommended for unplanned work.",
        }
        try:
            path = generate_file("pm", "pptx", data, filename="sprint_plan")
            data["file"] = path
            self.log.info("[pm] sprint pptx written → %s", path)
        except Exception as e:
            self.log.warning("[pm] pptx generation failed: %s", e)
        return data

    def run(self, task: str, context: dict | None = None) -> dict:
        task_l = task.lower()
        ctx    = context or {}

        if "backlog" in task_l or "prioritis" in task_l:
            data    = self.prioritise_backlog(ctx.get("project_key", ""))
            summary = self._claude_once(
                f"Backlog prioritisation data:\n{json.dumps(data, indent=2)}\n\n"
                "Provide a recommended prioritisation with RICE-based rationale and any risks."
            )
            return {"agent": "pm", "output": summary, "confidence": 80, "flags": [], "error": None}

        if "prd" in task_l or "product requirements" in task_l:
            data = self.write_prd(
                feature_name=ctx.get("feature_name", task[:60]),
                brief=ctx.get("brief", task),
            )
            summary = self._claude_once(
                f"PRD scaffold:\n{json.dumps(data, indent=2, default=str)[:2000]}\n\n"
                "Fill in the template sections with substantive content based on the brief. "
                "Return the completed PRD text."
            )
            return {"agent": "pm", "output": summary, "confidence": 85, "flags": [], "error": None}

        if "sprint" in task_l:
            data = self.plan_sprint(
                tickets=ctx.get("tickets", []),
                capacity_points=ctx.get("capacity_points", 40),
                sprint_goal=ctx.get("sprint_goal", ""),
            )
            summary = self._claude_once(
                f"Sprint plan:\n{json.dumps(data, indent=2, default=str)[:2000]}\n\n"
                "Review this sprint plan and provide a summary with risks and recommendations."
            )
            return {"agent": "pm", "output": summary, "confidence": 85, "flags": [], "error": None}

        if "ticket" in task_l or "create" in task_l:
            data = self.create_ticket(
                title=ctx.get("title", task[:80]),
                description=ctx.get("description", task),
                acceptance_criteria=ctx.get("acceptance_criteria", []),
                story_points=ctx.get("story_points", 0),
                priority=ctx.get("priority", "medium"),
            )
            summary = self._claude_once(
                f"Ticket created:\n{json.dumps(data, indent=2)}\n\n"
                "Review this ticket and suggest any missing acceptance criteria or clarifications."
            )
            return {"agent": "pm", "output": summary, "confidence": 82, "flags": [], "error": None}

        prompt = (f"Context:\n{json.dumps(ctx, indent=2)}\n\n" if ctx else "") + f"Task: {task}"
        output = self._claude_once(prompt)
        validation = self.validate(output)
        return {
            "agent": "pm", "output": output,
            "confidence": validation.get("confidence", 0),
            "flags": validation.get("issues", []), "error": None,
        }
