"""
critics/critic.py

Shared critic class used by all agents via BaseAgent.validate().
Calls Claude Haiku 4.5 with agent-type-specific validation prompts.
"""

from __future__ import annotations

import json
import logging
import os

from anthropic import Anthropic
from dotenv import load_dotenv

load_dotenv()

CRITIC_MODEL = "claude-haiku-4-5-20251001"

# Per-agent validation focus — each agent type gets a tailored prompt addition
VALIDATION_FOCUS: dict[str, str] = {
    "accountant": (
        "Focus on: amount plausibility (does the number make sense for the vendor/category), "
        "correct Schedule C category match, required flags present for contractor payments and "
        "large amounts (≥$600), confidence score is reasonable, QuickBooks code matches category."
    ),
    "tax": (
        "Focus on: calculation accuracy (re-check the maths for SE tax and income tax estimates), "
        "correct IRS rule or publication cited, 1099-NEC threshold logic correct ($600 rule applied), "
        "all required JSON fields present, no categorisation (that is the Accountant's job)."
    ),
    "pm": (
        "Focus on: acceptance criteria present and testable with Given/When/Then format, "
        "user value explicitly stated in 'so that' clause, story is sized for one sprint, "
        "RICE score fields all populated with numeric values."
    ),
    "marketing": (
        "Focus on: brand voice guidelines followed per Notion doc, exactly one CTA present, "
        "no banned phrases (ALL CAPS, excessive punctuation, 'guaranteed', 'free!'), "
        "reading level appropriate (Grade 8 or below), subject line ≤ 50 characters."
    ),
    "developer": (
        "Focus on: tests written for all changed code, minimal change principle followed "
        "(no unnecessary rewrites), all acceptance criteria addressed, no hardcoded secrets, "
        "PR description follows the required template."
    ),
    "manager": (
        "Focus on: all planned sub-tasks completed and results present, no conflicts or "
        "contradictions between different agents' outputs, final output is coherent and "
        "immediately actionable, approval submission includes full structured detail."
    ),
}

BASE_CRITIC_PROMPT = """\
You are a critic agent reviewing output from the '{agent_name}' agent.

Validation focus for this agent type:
{focus}

Output to review:
{output}

Return ONLY valid JSON — no prose, no markdown fences, no explanation outside the JSON:
{{"passed": true/false, "confidence": 0-100, "issues": ["issue1", "issue2"], \
"suggestion": "one suggestion or null"}}
"""


class Critic:
    """
    Validates agent output using Claude Haiku as a lightweight critic.

    Usage:
        critic = Critic("accountant")
        result = critic.validate(output_string)
        # result = {"passed": True, "confidence": 87, "issues": [], "suggestion": None}
    """

    def __init__(self, agent_name: str):
        self.agent_name = agent_name
        self.log = logging.getLogger(f"critic.{agent_name}")

        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise EnvironmentError("ANTHROPIC_API_KEY not found in environment / .env")
        self.client = Anthropic(api_key=api_key)

    def validate(self, output: str, context: str = "") -> dict:
        """
        Validates `output` using Claude Haiku.

        Parameters
        ----------
        output  : the agent output string to validate
        context : optional extra context (e.g. original task, input data)

        Returns
        -------
        dict with keys: passed (bool), confidence (int 0-100),
                        issues (list[str]), suggestion (str | None)
        """
        focus = VALIDATION_FOCUS.get(
            self.agent_name,
            "Focus on accuracy, completeness, and quality."
        )

        full_output = output
        if context:
            full_output = f"Context:\n{context}\n\nOutput:\n{output}"

        prompt = BASE_CRITIC_PROMPT.format(
            agent_name=self.agent_name,
            focus=focus,
            output=full_output[:6000],  # truncate to stay within token budget
        )

        try:
            resp = self.client.messages.create(
                model=CRITIC_MODEL,
                max_tokens=512,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = ""
            for block in resp.content:
                if hasattr(block, "text"):
                    raw += block.text

            # Strip markdown fences if Claude wrapped the JSON anyway
            raw = raw.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
                raw = raw.strip()

            result = json.loads(raw)
            self.log.info(
                "Validation complete  passed=%s  confidence=%s  issues=%d",
                result.get("passed"),
                result.get("confidence"),
                len(result.get("issues", [])),
            )
            return result

        except json.JSONDecodeError as exc:
            self.log.error("Critic returned non-JSON: %s | raw=%r", exc, raw[:200])
            return {
                "passed": False,
                "confidence": 0,
                "issues": [f"Critic returned non-JSON response: {exc}"],
                "suggestion": None,
            }
        except Exception as exc:
            self.log.error("Critic error: %s", exc)
            return {
                "passed": False,
                "confidence": 0,
                "issues": [str(exc)],
                "suggestion": None,
            }
