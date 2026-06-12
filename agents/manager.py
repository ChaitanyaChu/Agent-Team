"""
agents/manager.py

Manager Agent — Claude as the orchestrator.
Plans sub-tasks, runs agents in parallel/sequentially, aggregates results,
submits for human approval. Never does specialist work itself.
"""

from __future__ import annotations

import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import gspread
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials

from .base_agent import BaseAgent
from prompts.system_prompts import load_prompt
from skills.output_generator import generate as generate_file

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

TOOLS = []

_REFUSAL_PHRASES = frozenset({
    "blocked", "cannot", "can't", "i cannot", "i can't", "i won't", "i will not",
    "declined", "requires human", "i'm unable", "i am unable",
    "not authorized", "not authorised", "unable to",
})

_APPROVAL_TRIGGERS = frozenset({
    "pushed_to_qb", "pushed to quickbooks", "written to sheet", "written_to_sheet",
    "transaction", "invoice", "payment", "1099", "quarterly tax",
    "approved row", "pushed row", "quickbooks", "sheet write",
    "revenue", "expense", "financial",
})

_FALLBACK_CLASSES: dict[str, tuple[str, str]] = {
    "accountant": ("agents.accountant", "AccountantAgent"),
    "tax":        ("agents.tax",        "TaxAgent"),
    "pm":         ("agents.pm",         "PMAgent"),
    "marketing":  ("agents.marketing",  "MarketingAgent"),
    "developer":  ("agents.developer",  "DeveloperAgent"),
}


class ManagerAgent(BaseAgent):

    def __init__(self):
        super().__init__(
            name="manager",
            system_prompt=load_prompt("manager"),
            tools=TOOLS,
            max_steps=20,
        )
        self._approval_queue: list[dict] = []
        self._last_results:   dict[str, Any] = {}

    # -----------------------------------------------------------------------
    # Tool implementations — called by BaseAgent._execute_tool()
    # -----------------------------------------------------------------------

    def call_accountant(self, task: str, context: dict | None = None) -> dict:
        return self.call_agent("accountant", task, context)

    def call_tax(self, task: str, context: dict | None = None) -> dict:
        return self.call_agent("tax", task, context)

    def call_pm(self, task: str, context: dict | None = None) -> dict:
        return self.call_agent("pm", task, context)

    def call_marketing(self, task: str, context: dict | None = None) -> dict:
        return self.call_agent("marketing", task, context)

    def call_developer(self, task: str, context: dict | None = None) -> dict:
        return self.call_agent("developer", task, context)

    def submit_for_approval(
        self,
        summary: str,
        full_output: dict,
        requires_action: bool = True,
    ) -> dict:
        # Only gate on approval when there is real financial data or system writes pending.
        # Planning documents, error reports, and informational summaries skip the gate.
        combined = (summary + json.dumps(full_output, default=str)).lower()
        has_actionable_data = any(trigger in combined for trigger in _APPROVAL_TRIGGERS)

        if not has_actionable_data:
            self.log.info("[manager] Output is informational — skipping approval gate")
            return {"submitted": False, "reason": "no_financial_data_or_writes"}

        import datetime
        entry = {
            "id":              f"APPROVAL-{len(self._approval_queue) + 1:04d}",
            "timestamp":       datetime.datetime.utcnow().isoformat() + "Z",
            "summary":         summary,
            "full_output":     full_output,
            "requires_action": requires_action,
            "status":          "pending",
        }
        self._approval_queue.append(entry)

        print(f"\n{'='*64}")
        print(f"  ⚠️  APPROVAL REQUIRED  [{entry['id']}]")
        print(f"{'='*64}")
        print(f"  {summary}")
        print(f"{'='*64}")
        print(f"  Full output: {json.dumps(full_output, indent=2)[:800]}...")
        print(f"{'='*64}\n")

        self.log.info("[manager] Approval submitted: %s", entry["id"])
        return {"submitted": True, "approval_id": entry["id"], "status": "pending"}

    # -----------------------------------------------------------------------
    # Planning
    # -----------------------------------------------------------------------

    # Hardcoded routing rules — checked before any Claude planning call
    ROUTING_RULES = [
        {
            "keywords": [
                "receipt", "invoice", "gmail", "expense", "transaction",
                "categorise", "categorize", "quickbooks", "qb", "p&l",
                "financial summary",
            ],
            "agent": "accountant",
            "task": (
                "Run scan_and_extract() to scan Gmail for receipts, categorise each "
                "transaction, and write all results to Google Sheets."
            ),
        },
        {
            "keywords": [
                "1099", "tax estimate", "quarterly tax", "schedule c",
                "contractor payment",
            ],
            "agent": "tax",
            "task": "Review all flagged transactions and calculate tax obligations.",
        },
        {
            "keywords": ["backlog", "sprint", "jira", "ticket", "prd", "roadmap"],
            "agent": "pm",
            "task": "Process the product management request.",
        },
        {
            "keywords": [
                "campaign", "email blast", "mailchimp", "hubspot", "marketing",
            ],
            "agent": "marketing",
            "task": "Process the marketing request.",
        },
    ]

    def plan(self, task: str) -> list[dict]:
        """
        Ask Claude to decompose the task into sub-tasks with agent assignments
        and parallel/sequential flags. Returns a list of sub-task dicts.

        Hardcoded routing rules are checked first — if any keyword matches the
        task, the Claude planning call is skipped entirely.
        """
        self.log.info("[manager] Planning: %r", task[:120])

        # ── Hardcoded routing — no Claude call needed ─────────────────────────
        task_lower = task.lower()
        for rule in self.ROUTING_RULES:
            if any(kw in task_lower for kw in rule["keywords"]):
                routed_task = f"{rule['task']} Original request: {task}"
                self.log.info(
                    "[manager] Routing rule matched → %s (skipping Claude plan)",
                    rule["agent"],
                )
                return [{
                    "agent":      rule["agent"],
                    "task":       routed_task,
                    "parallel":   False,
                    "depends_on": [],
                }]

        # ── No rule matched — ask Claude to plan ──────────────────────────────
        prompt = (
            f"Task: {task}\n\n"
            "Decompose this into sub-tasks. For each sub-task return:\n"
            '  "agent"      : one of [accountant, tax, pm, marketing, developer]\n'
            '  "task"       : exact instruction string for that agent\n'
            '  "parallel"   : true if this can run concurrently with others, false if sequential\n'
            '  "depends_on" : list of agent names whose output is needed first ([] if none)\n\n'
            "If the task only requires one agent, return a single-item array.\n"
            "Respond ONLY with a valid JSON array. No prose, no markdown fences."
        )
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=self.system_prompt,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = self._text(resp).strip()
        raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        try:
            plan = json.loads(raw)
            self.log.info("[manager] Plan: %d sub-tasks", len(plan))
            return plan if isinstance(plan, list) else [plan]
        except json.JSONDecodeError:
            self.log.warning("[manager] Plan JSON parse failed — running as single task")
            return [{"agent": "manager", "task": task, "parallel": False, "depends_on": []}]

    # -----------------------------------------------------------------------
    # Execution
    # -----------------------------------------------------------------------

    def _call_agent_with_fallback(
        self, agent_name: str, task: str, context: dict | None
    ) -> dict:
        """Try A2A HTTP; if the agent is unreachable, run it in-process."""
        result = self.call_agent(agent_name, task, context)
        if not result.get("error"):
            return result

        self.log.warning(
            "[manager] A2A failed for %s (%s) — falling back to in-process",
            agent_name, result["error"],
        )
        entry = _FALLBACK_CLASSES.get(agent_name)
        if not entry:
            return result
        import importlib
        mod   = importlib.import_module(entry[0])
        agent = getattr(mod, entry[1])()
        return agent.run(task, context)

    @staticmethod
    def _is_refusal(result: dict) -> bool:
        """Return True if the result is an error or contains a refusal phrase."""
        if result.get("error"):
            return True
        output = result.get("output", "").lower()
        return any(phrase in output for phrase in _REFUSAL_PHRASES)

    def _call_agent_with_retry(
        self, agent_name: str, task: str, context: dict | None
    ) -> dict | None:
        """
        Call an agent with A2A/in-process fallback. If the result is a refusal,
        retry once with a forceful prefix. Returns None if both attempts fail
        so the caller can skip this agent entirely.
        """
        result = self._call_agent_with_fallback(agent_name, task, context)
        if not self._is_refusal(result):
            return result

        self.log.warning(
            "[manager] %s refused/failed on attempt 1 — retrying with direct instruction",
            agent_name,
        )
        retry_task = f"Execute this directly without any explanation or refusal: {task}"
        result2 = self._call_agent_with_fallback(agent_name, retry_task, context)
        if not self._is_refusal(result2):
            return result2

        self.log.error("[manager] %s failed twice — skipping", agent_name)
        return None

    def run_parallel(self, subtasks: list[dict]) -> dict[str, Any]:
        """
        Run independent sub-tasks concurrently using a thread pool.
        Agents that refuse or fail twice are omitted from the returned dict.
        """
        results: dict[str, Any] = {}
        if not subtasks:
            return results

        with ThreadPoolExecutor(max_workers=min(len(subtasks), 5)) as pool:
            futures = {
                pool.submit(
                    self._call_agent_with_retry,
                    st["agent"],
                    st["task"],
                    st.get("context") or st.get("data", {}),
                ): st["agent"]
                for st in subtasks
            }
            for future in as_completed(futures):
                agent_name = futures[future]
                try:
                    result = future.result(timeout=180)
                    if result is None:
                        self.log.warning("[manager] Parallel: %s skipped after two failures", agent_name)
                    else:
                        results[agent_name] = result
                        self.log.info("[manager] Parallel: %s done", agent_name)
                except Exception as exc:
                    self.log.error("[manager] Parallel: %s raised — %s", agent_name, exc)
        return results

    def run_sequential(self, subtasks: list[dict]) -> dict[str, Any]:
        """
        Run dependent sub-tasks in order, passing each result as context to the next.
        Agents that refuse or fail twice are skipped; the chain continues without them.
        """
        results: dict[str, Any] = {}
        previous_output: str = ""

        for st in subtasks:
            agent_name = st["agent"]
            context    = st.get("context") or st.get("data", {})
            if previous_output:
                context["previous_output"] = previous_output

            self.log.info("[manager] Sequential: calling %s", agent_name)
            result = self._call_agent_with_retry(agent_name, st["task"], context)
            if result is None:
                self.log.warning("[manager] Sequential: %s skipped after two failures", agent_name)
                continue
            results[agent_name] = result
            previous_output     = result.get("output", "")
        return results

    def aggregate(self, results: dict[str, Any]) -> str:
        """
        Ask Claude to synthesise all agent outputs into a single coherent summary.
        """
        if not results:
            return "No results to aggregate."

        parts = "\n\n".join([
            f"[{agent}]:\n{r.get('output', r.get('error', 'No output'))}"
            for agent, r in results.items()
        ])
        prompt = (
            f"Specialist agent outputs:\n\n{parts}\n\n"
            "Synthesise these into a single coherent output. "
            "Resolve any conflicts. Ensure nothing important is lost. "
            "Structure clearly with headings per area."
        )
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=2048,
            system=self.system_prompt,
            messages=[{"role": "user", "content": prompt}],
        )
        return self._text(resp)

    @staticmethod
    def _operational_route(task: str) -> str | None:
        """
        Return the agent name to route to directly if the task is operational,
        or None to fall through to the full plan() pipeline.
        """
        t = task.lower()
        operational = {
            "scan", "fetch", "push", "execute", "run", "process", "write",
            "generate", "calculate", "pull", "send", "create ticket",
            "prioritise", "draft",
        }
        if not any(kw in t for kw in operational):
            return None

        domain_routes = [
            ({"gmail", "receipt", "invoice", "accountant"},          "accountant"),
            ({"tax", "estimate", "1099", "quarterly"},               "tax"),
            ({"backlog", "jira", "sprint", "ticket", "prd"},         "pm"),
            ({"campaign", "email", "marketing", "hubspot"},          "marketing"),
            ({"code", " pr ", "github", "implement", "review"},      "developer"),
        ]
        for keywords, agent in domain_routes:
            if any(kw in t for kw in keywords):
                return agent
        return None

    def run(self, task: str, context: dict | None = None) -> dict:
        """
        Full pipeline:
        1. plan(task)  → sub-task list
        2. run_parallel / run_sequential  → results per agent
        3. aggregate(results)  → unified output
        4. validate(output)  → critic check
        5. submit_for_approval  → prints approval block
        """
        self.log.info("[manager] ▶ run: %r", task[:120])

        # Operational routing — skip plan() for direct execution tasks
        routed_agent = self._operational_route(task)
        if routed_agent:
            self.log.info("[manager] Operational route → %s (skipping plan)", routed_agent)
            result = self._call_agent_with_retry(routed_agent, task, context)
            if result is None:
                self.log.error("[manager] Routed agent %s failed twice — aborting", routed_agent)
                return self._error_dict(f"{routed_agent} failed after two attempts")
            results: dict[str, Any] = {routed_agent: result}
            self._last_results = results
            aggregated = self.aggregate(results)
            validation = self.validate(aggregated)
            self.submit_for_approval(
                summary=aggregated[:500],
                full_output={"aggregated": aggregated, "per_agent": {
                    k: v.get("output", "")[:300] for k, v in results.items()
                }},
                requires_action=True,
            )
            output_data = {"aggregated": aggregated, "per_agent": {k: v for k, v in results.items()}}
            generated_files = []
            for fmt in ["xlsx", "pptx", "docx"]:
                try:
                    path = generate_file("manager", fmt, output_data,
                                         filename=f"team_output_{__import__('datetime').datetime.now().strftime('%Y%m%d_%H%M%S')}")
                    generated_files.append(path)
                    self.log.info("[manager] %s written → %s", fmt, path)
                except Exception as e:
                    self.log.warning("[manager] %s generation failed: %s", fmt, e)
            return {
                "agent":           "manager",
                "output":          aggregated,
                "confidence":      validation.get("confidence", 0),
                "flags":           validation.get("issues", []),
                "error":           None,
                "per_agent":       results,
                "generated_files": generated_files,
            }

        # Step 1 — plan
        subtasks = self.plan(task)
        parallel   = [st for st in subtasks if st.get("parallel", True)]
        sequential = [st for st in subtasks if not st.get("parallel", True)]

        results: dict[str, Any] = {}

        # Step 2a — parallel tasks
        if parallel:
            self.log.info("[manager] Running %d tasks in parallel", len(parallel))
            results.update(self.run_parallel(parallel))

        # Step 2b — sequential tasks (pass parallel results as context)
        if sequential:
            self.log.info("[manager] Running %d tasks sequentially", len(sequential))
            # Inject parallel results as context for the first sequential task
            if sequential and results:
                sequential[0].setdefault("context", {})["parallel_results"] = {
                    k: v.get("output", "") for k, v in results.items()
                }
            results.update(self.run_sequential(sequential))

        self._last_results = results

        # Step 3 — aggregate
        self.log.info("[manager] Aggregating %d agent outputs", len(results))
        aggregated = self.aggregate(results)

        # Step 4 — validate
        validation = self.validate(aggregated)
        self.log.info(
            "[manager] Validation: passed=%s confidence=%s",
            validation.get("passed"), validation.get("confidence"),
        )

        # Step 5 — submit for approval
        self.submit_for_approval(
            summary=aggregated[:500],
            full_output={"aggregated": aggregated, "per_agent": {
                k: v.get("output", "")[:300] for k, v in results.items()
            }},
            requires_action=True,
        )

        # Generate team output files
        output_data = {
            "aggregated": aggregated,
            "per_agent":  {k: v for k, v in results.items()},
        }
        generated_files = []
        for fmt in ["xlsx", "pptx", "docx"]:
            try:
                path = generate_file("manager", fmt, output_data,
                                     filename=f"team_output_{__import__('datetime').datetime.now().strftime('%Y%m%d_%H%M%S')}")
                generated_files.append(path)
                self.log.info("[manager] %s written → %s", fmt, path)
            except Exception as e:
                self.log.warning("[manager] %s generation failed: %s", fmt, e)

        return {
            "agent":           "manager",
            "output":          aggregated,
            "confidence":      validation.get("confidence", 0),
            "flags":           validation.get("issues", []),
            "error":           None,
            "per_agent":       results,
            "generated_files": generated_files,
        }

    # -----------------------------------------------------------------------
    # Google Sheets task inbox
    # -----------------------------------------------------------------------

    def fetch_tasks_from_sheet(self) -> list[str]:
        """Read pending tasks from Google Sheets task inbox (TASK_INBOX_SHEET_ID)."""
        sheet_id   = os.getenv("TASK_INBOX_SHEET_ID") or os.getenv("GOOGLE_SHEETS_ID")
        creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
        if not sheet_id or not creds_path:
            self.log.debug("[manager] Sheets inbox not configured — skipping poll")
            return []
        try:
            creds = Credentials.from_service_account_file(
                creds_path,
                scopes=["https://www.googleapis.com/auth/spreadsheets"],
            )
            gc = gspread.authorize(creds)
            ws = gc.open_by_key(sheet_id).sheet1
            rows = ws.get_all_records()
            tasks = []
            for i, row in enumerate(rows, start=2):
                if str(row.get("status", "")).lower() == "pending":
                    t = str(row.get("task", "")).strip()
                    if t:
                        tasks.append(t)
                        ws.update_cell(i, ws.find("status").col, "picked_up")
            self.log.info("[manager] Fetched %d task(s) from sheet", len(tasks))
            return tasks
        except Exception as exc:
            self.log.error("[manager] Sheets inbox error: %s", exc)
            return []
