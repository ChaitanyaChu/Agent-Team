"""
agents/marketing.py

Marketing Agent — campaigns, CRM segmentation, brand voice, performance analysis.
Reads brand guidelines from Notion on every run. Never sends without approval.
MCP: Gmail, Google Drive, Google Calendar (Mailchimp, HubSpot, Notion when configured)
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


class MarketingAgent(BaseAgent):

    def __init__(self):
        super().__init__(
            name="marketing",
            system_prompt=load_prompt("marketing"),
            mcp_servers=MCP_SERVERS,
            tools=TOOLS,
        )
        self._brand_guidelines: dict | None = None

    # -----------------------------------------------------------------------
    # Tool implementations
    # -----------------------------------------------------------------------

    def load_brand_guidelines(self) -> dict:
        """Load brand voice from Notion MCP. Falls back to hardcoded defaults."""
        if self._brand_guidelines:
            return self._brand_guidelines
        # Notion MCP will supply the real guidelines when connected
        self._brand_guidelines = {
            "tone":             "confident, direct, human — never corporate jargon",
            "voice":            "We speak to a smart, busy professional",
            "cta_style":        "One clear action per message",
            "banned_phrases":   ["leverage", "synergy", "paradigm shift", "world-class",
                                  "robust", "cutting-edge", "innovative solution"],
            "reading_level":    "Grade 8 or below",
            "subject_line_max": 50,
            "source":           "notion_mcp_placeholder — update with real Notion page ID",
        }
        return self._brand_guidelines

    def draft_campaign(
        self,
        brief: str,
        segment: str = "all_active",
        tone: str = "educational",
        send_date: str = "",
    ) -> dict:
        """Draft scaffold — Claude writes actual copy via reasoning in the tool loop."""
        guidelines = self.load_brand_guidelines()
        data = {
            "brief":         brief,
            "segment":       segment,
            "tone":          tone,
            "send_date":     send_date or "TBD",
            "brand_voice":   guidelines,
            "draft_sections": {
                "subject_line": "TBD — Claude generates via reasoning (max 50 chars)",
                "preview_text": "TBD — complements subject, 50-90 chars",
                "header":       "TBD",
                "body":         "TBD — hook → problem → solution → social proof → CTA",
                "cta_button":   "TBD — action verb + value",
                "footer":       "Unsubscribe | View in browser",
            },
            "checklist": [
                "Brand voice guidelines applied",
                "Exactly one CTA",
                "No banned phrases",
                "Subject ≤ 50 chars",
                "Reading level Grade 8 or below",
                "Unsubscribe link present",
            ],
            "status": "draft — pending human approval before send",
        }
        try:
            path = generate_file("marketing", "pptx", data, filename="campaign_brief")
            data["file"] = path
            self.log.info("[marketing] campaign pptx written → %s", path)
        except Exception as e:
            self.log.warning("[marketing] pptx generation failed: %s", e)
        return data

    def analyse_performance(
        self, campaign_id: str = "", date_range: str = "last_30_days"
    ) -> dict:
        """Mailchimp/HubSpot MCP provides real metrics when connected."""
        return {
            "campaign_id":  campaign_id or "all",
            "date_range":   date_range,
            "benchmarks": {
                "open_rate":     "Target ≥ 25% (industry avg ~22%)",
                "click_rate":    "Target ≥ 3% (industry avg ~2.5%)",
                "unsubscribe":   "Flag if > 0.3%",
                "bounce_rate":   "Flag if > 2%",
            },
            "source": "mailchimp_hubspot_mcp_placeholder",
        }

    def get_audience(self, segment_criteria: dict) -> dict:
        """HubSpot CRM MCP query — returns contact segment."""
        return {
            "criteria":       segment_criteria,
            "source":         "hubspot_mcp_placeholder",
            "note":           "HubSpot MCP will return real contact list when configured.",
            "estimated_count":None,
        }

    def suggest_ab_test(
        self,
        campaign_brief: str,
        current_metric: float = 0.0,
        variable_to_test: str = "subject_line",
    ) -> dict:
        """Return an A/B test design scaffold."""
        return {
            "hypothesis":       f"Changing {variable_to_test} will improve performance",
            "variable":         variable_to_test,
            "control":          "Current version",
            "variant_b":        "TBD — Claude generates via reasoning",
            "primary_metric":   "click_through_rate" if variable_to_test != "subject_line" else "open_rate",
            "current_baseline": current_metric,
            "sample_size":      "Minimum 500 per variant for significance",
            "duration":         "Run for at least 4 hours before declaring winner",
            "significance":     "95% confidence threshold",
        }

    def submit_draft_for_approval(
        self, draft: dict, send_to: str = "", estimated_reach: int = 0
    ) -> dict:
        """Approval gate — never sends without human review."""
        print(f"\n{'='*64}")
        print(f"  ⚠️  MARKETING APPROVAL REQUIRED")
        print(f"  Brief:   {draft.get('brief', 'N/A')[:80]}")
        print(f"  Segment: {draft.get('segment', 'N/A')}")
        print(f"  Reach:   {estimated_reach or 'TBD'}")
        print(f"{'='*64}\n")
        return {"submitted": True, "status": "pending_approval", "draft": draft}

    def run(self, task: str, context: dict | None = None) -> dict:
        task_l = task.lower()
        ctx    = context or {}

        self.load_brand_guidelines()

        if "campaign" in task_l or "draft" in task_l or "email" in task_l:
            data = self.draft_campaign(
                brief=ctx.get("brief", task),
                segment=ctx.get("segment", "all_active"),
                tone=ctx.get("tone", "educational"),
            )
            summary = self._claude_once(
                f"Campaign scaffold:\n{json.dumps(data, indent=2, default=str)[:2000]}\n\n"
                "Write the actual campaign copy: subject line (≤50 chars), preview text, "
                "header, body (hook → problem → solution → CTA), and CTA button text. "
                "Follow the brand voice guidelines exactly."
            )
            return {"agent": "marketing", "output": summary, "confidence": 80, "flags": [], "error": None}

        if "performance" in task_l or "analytics" in task_l or "metrics" in task_l:
            data = self.analyse_performance(ctx.get("campaign_id", ""), ctx.get("date_range", "last_30_days"))
            summary = self._claude_once(
                f"Campaign performance data:\n{json.dumps(data, indent=2)}\n\n"
                "Analyse this data and provide three actionable recommendations."
            )
            return {"agent": "marketing", "output": summary, "confidence": 85, "flags": [], "error": None}

        if "segment" in task_l or "audience" in task_l or "crm" in task_l:
            data = self.get_audience(ctx.get("segment_criteria", {}))
            summary = self._claude_once(
                f"Audience segment data:\n{json.dumps(data, indent=2)}\n\n"
                "Suggest the most effective messaging approach for this segment."
            )
            return {"agent": "marketing", "output": summary, "confidence": 80, "flags": [], "error": None}

        prompt = (f"Context:\n{json.dumps(ctx, indent=2)}\n\n" if ctx else "") + f"Task: {task}"
        output = self._claude_once(prompt)
        validation = self.validate(output)
        return {
            "agent": "marketing", "output": output,
            "confidence": validation.get("confidence", 0),
            "flags": validation.get("issues", []), "error": None,
        }
