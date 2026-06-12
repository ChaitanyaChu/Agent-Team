"""
agents/base_agent.py

Foundation class every agent inherits from.
Implements: Claude API tool-use loop, critic validation, A2A HTTP calls,
            structured return dict, step logging.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import httpx
from anthropic import Anthropic
from dotenv import load_dotenv

# Load .env from project root (two levels up from agents/)
_ROOT = os.path.join(os.path.dirname(__file__), "..")
load_dotenv(os.path.join(_ROOT, ".env"))

# ---------------------------------------------------------------------------
# Logging — colour-coded by agent name
# ---------------------------------------------------------------------------

_COLOURS = {
    "manager":    "\033[95m",   # magenta
    "accountant": "\033[94m",   # blue
    "tax":        "\033[92m",   # green
    "pm":         "\033[96m",   # cyan
    "marketing":  "\033[93m",   # yellow
    "developer":  "\033[91m",   # red
}
_RESET = "\033[0m"
_BOLD  = "\033[1m"


class _ColouredFormatter(logging.Formatter):
    def __init__(self, agent_name: str):
        super().__init__()
        self._colour = _COLOURS.get(agent_name, "")

    def format(self, record: logging.LogRecord) -> str:
        ts   = self.formatTime(record, "%H:%M:%S")
        name = record.name
        msg  = record.getMessage()
        lvl  = record.levelname[0]
        return f"{self._colour}{ts}  [{name}]  {lvl}  {msg}{_RESET}"


def _make_logger(agent_name: str) -> logging.Logger:
    log = logging.getLogger(f"agent.{agent_name}")
    if not log.handlers:
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(_ColouredFormatter(agent_name))
        log.addHandler(h)
        log.setLevel(logging.INFO)
        log.propagate = False
    return log


# ---------------------------------------------------------------------------
# BaseAgent
# ---------------------------------------------------------------------------

class BaseAgent:
    """
    Parameters
    ----------
    name          : agent identifier — must match registry.json key
    system_prompt : full resolved system prompt (skills already embedded)
    model         : Claude model string
    mcp_servers   : list of {"type": "url", "url": "...", "name": "..."} dicts
    tools         : list of Anthropic tool definition dicts
    max_steps     : max tool-use loop iterations (default 15)
    """

    CRITIC_MODEL   = "claude-haiku-4-5-20251001"
    DEFAULT_MODEL  = "claude-sonnet-4-6"
    REGISTRY_PATH  = os.path.join(_ROOT, "registry.json")

    def __init__(
        self,
        name: str,
        system_prompt: str,
        model: str | None = None,
        mcp_servers: list[dict] | None = None,
        tools: list[dict] | None = None,
        max_steps: int = 15,
    ):
        self.name          = name
        self.system_prompt = system_prompt
        self.model         = model or self.DEFAULT_MODEL
        self.mcp_servers   = mcp_servers or []
        self.tools         = tools or []
        self.max_steps     = max_steps
        self.log           = _make_logger(name)

        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise EnvironmentError(
                "ANTHROPIC_API_KEY not set. Add it to .env or your environment."
            )
        self.client = Anthropic(api_key=api_key)

        # Registry — used for A2A port look-ups
        try:
            with open(self.REGISTRY_PATH) as f:
                raw = json.load(f)
                # Support both {"agents": {...}} and flat {"manager": {...}} schemas
                self._registry: dict = raw.get("agents", raw)
        except FileNotFoundError:
            self.log.warning("registry.json not found — A2A calls will not work")
            self._registry = {}

    # -----------------------------------------------------------------------
    # Public API
    # -----------------------------------------------------------------------

    def run(self, task: str, context: dict | None = None) -> dict:
        """
        Single Claude call — no tool-use loop. Python executes, Claude thinks.
        Subclasses override to do Python work first, then call _claude_once() for review.
        """
        self.log.info("[%s] run: task=%r", self.name, task[:100])
        messages = self._build_messages(task, context or {})
        output   = self._claude_once(messages[0]["content"])
        validation = self.validate(output)
        return {
            "agent":      self.name,
            "output":     output,
            "confidence": validation.get("confidence", 0),
            "flags":      validation.get("issues", []),
            "error":      None,
        }

    def validate(self, output: str) -> dict:
        """
        Calls Claude Haiku as an inline critic.
        Returns {"passed": bool, "confidence": int, "issues": list[str], "suggestion": str|None}
        """
        # Import here to avoid circular at module load time
        from critics.critic import Critic
        return Critic(self.name).validate(output)

    def call_agent(self, agent_name: str, task: str, data: dict | None = None) -> dict:
        """
        A2A: HTTP POST to another agent's /run endpoint (looked up from registry.json).
        Returns structured response or error dict if the agent is unreachable.
        """
        entry = self._registry.get(agent_name)
        if not entry:
            msg = f"Agent '{agent_name}' not found in registry.json"
            self.log.error("[%s] A2A: %s", self.name, msg)
            return self._error_dict(msg)

        port = entry.get("port")
        if not port:
            return self._error_dict(f"No port defined for agent '{agent_name}'")

        url     = f"http://localhost:{port}/run"
        payload = {"task": task, "input": data or {}, "caller": self.name}

        self.log.info("[%s] A2A → %s at %s", self.name, agent_name, url)
        try:
            resp = httpx.post(url, json=payload, timeout=120.0)
            resp.raise_for_status()
            return resp.json()
        except httpx.ConnectError:
            msg = f"Could not connect to {agent_name} at {url} — is it running?"
            self.log.error("[%s] A2A: %s", self.name, msg)
            return self._error_dict(msg)
        except httpx.HTTPStatusError as exc:
            msg = f"HTTP {exc.response.status_code} from {agent_name}: {exc.response.text[:200]}"
            self.log.error("[%s] A2A: %s", self.name, msg)
            return self._error_dict(msg)
        except Exception as exc:
            self.log.error("[%s] A2A: unexpected error calling %s: %s", self.name, agent_name, exc)
            return self._error_dict(str(exc))

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _claude_once(self, prompt: str, max_tokens: int = 4096) -> str:
        """Single Claude API call with no tools. Returns the text response."""
        try:
            resp = self.client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=self.system_prompt,
                messages=[{"role": "user", "content": prompt}],
            )
            return self._text(resp)
        except Exception as exc:
            self.log.error("[%s] Claude call failed: %s", self.name, exc)
            return f"Error: {exc}"

    def _build_messages(self, task: str, context: dict) -> list:
        if context:
            content = f"Context:\n{json.dumps(context, indent=2)}\n\nTask:\n{task}"
        else:
            content = task
        return [{"role": "user", "content": content}]

    @staticmethod
    def _text(response) -> str:
        parts = []
        for block in response.content:
            if hasattr(block, "text"):
                parts.append(block.text)
        return "\n".join(parts)

    @staticmethod
    def _error_dict(message: str) -> dict:
        return {
            "agent":      "unknown",
            "output":     message,
            "confidence": 0,
            "flags":      [message],
            "error":      message,
        }
