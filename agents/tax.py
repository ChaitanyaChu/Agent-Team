"""
agents/tax.py

Tax Agent — called by Accountant Agent and Manager Agent.
1099-NEC tracking, quarterly estimates, deduction review, year-end package.
Never categorises transactions.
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


class TaxAgent(BaseAgent):

    def __init__(self):
        super().__init__(
            name="tax",
            system_prompt=load_prompt("tax"),
            mcp_servers=MCP_SERVERS,
            tools=TOOLS,
        )
        self._contractor_ytd: dict[str, float] = {}

    # -----------------------------------------------------------------------
    # Tool implementations
    # -----------------------------------------------------------------------

    def review_transaction(self, transaction: dict) -> dict:
        """Check 1099 status, deduction eligibility, flag anything needing CPA."""
        vendor   = transaction.get("vendor", "Unknown")
        amount   = float(transaction.get("amount", 0))
        category = transaction.get("category", "")
        flags    = transaction.get("flags", [])

        result: dict = {
            "vendor":               vendor,
            "amount":               amount,
            "tax_flags":            [],
            "1099_status":          "not_applicable",
            "deduction_notes":      [],
            "estimated_tax_impact": None,
            "cpa_review_required":  False,
            "irc_citations":        [],
        }

        # 1099-NEC check — IRC §6041A
        is_contractor = (
            "contractor_payment" in flags
            or "Contract labor" in category
            or "6010" == transaction.get("qb_code", "")
        )
        if is_contractor:
            self._contractor_ytd[vendor] = self._contractor_ytd.get(vendor, 0.0) + amount
            ytd = self._contractor_ytd[vendor]
            if ytd >= 600:
                result["1099_status"] = "required"
                result["tax_flags"].append(
                    f"1099-NEC required — YTD total ${ytd:,.2f} ≥ $600 threshold (IRC §6041A)"
                )
                result["irc_citations"].append("IRC §6041A — 1099-NEC requirement")
            else:
                result["1099_status"] = "tracking"
                result["tax_flags"].append(
                    f"1099-NEC tracking — YTD ${ytd:,.2f} (threshold $600)"
                )

        # Deduction-specific notes
        if "Travel" in category or "Meal" in category:
            result["deduction_notes"].append(
                "Meals: 50% deductible per IRC §274(n). "
                "Document: date, attendees, business purpose."
            )
            result["irc_citations"].append("IRC §274(n) — 50% meal deduction limit")

        if "home office" in category.lower():
            result["deduction_notes"].append(
                "Home office: exclusive/regular use required (IRC §280A). "
                "Two methods: simplified ($5/sqft, max $1,500) or actual."
            )
            result["irc_citations"].append("IRC §280A — home office deduction")

        if amount >= 2500:
            result["deduction_notes"].append(
                f"${amount:,.2f} may qualify for Section 179 immediate expensing (2024 limit $1.22M)."
            )
            result["irc_citations"].append("IRC §179 — Section 179 expensing")

        # Estimated tax impact (combined SE + income tax approx 30%)
        result["estimated_tax_impact"] = round(amount * 0.30, 2)

        if amount >= 5000:
            result["cpa_review_required"] = True
            result["tax_flags"].append("Large transaction — CPA review recommended")

        return result

    def quarterly_estimate(
        self,
        ytd_revenue: float,
        ytd_expenses: float,
        quarter: int,
        year: int | None = None,
    ) -> dict:
        """Calculate quarterly estimated tax (Form 1040-ES) for a US LLC Schedule C filer."""
        import datetime
        year = year or datetime.date.today().year

        net_income = ytd_revenue - ytd_expenses
        if net_income <= 0:
            return {
                "quarter": quarter, "year": year,
                "estimated_tax_due": 0.0,
                "note": "Net income ≤ 0 — no estimated tax owed this quarter.",
            }

        # SE tax: net income × 0.9235 × 0.153
        se_base    = net_income * 0.9235
        se_tax     = se_base * 0.153
        se_ded     = se_tax * 0.50  # 50% of SE tax deductible (Schedule 1)

        # Taxable income for income tax
        std_ded    = 14600  # 2024 single filer standard deduction
        taxable    = max(0, net_income - se_ded - std_ded)

        # 2024 income tax brackets (single)
        if taxable <= 11600:
            inc_tax = taxable * 0.10
        elif taxable <= 47150:
            inc_tax = 1160 + (taxable - 11600) * 0.12
        elif taxable <= 100525:
            inc_tax = 5426 + (taxable - 47150) * 0.22
        elif taxable <= 191950:
            inc_tax = 17168.50 + (taxable - 100525) * 0.24
        else:
            inc_tax = 39110.50 + (taxable - 191950) * 0.32

        total_annual     = round(se_tax + inc_tax, 2)
        quarterly_due    = round(total_annual / 4, 2)

        due_dates = {1: f"Apr 15 {year}", 2: f"Jun 16 {year}",
                     3: f"Sep 15 {year}", 4: f"Jan 15 {year + 1}"}

        result = {
            "quarter":              quarter,
            "year":                 year,
            "due_date":             due_dates.get(quarter, "TBD"),
            "ytd_revenue":          round(ytd_revenue, 2),
            "ytd_expenses":         round(ytd_expenses, 2),
            "ytd_net_income":       round(net_income, 2),
            "se_tax":               round(se_tax, 2),
            "se_deduction":         round(se_ded, 2),
            "income_tax_estimate":  round(inc_tax, 2),
            "total_annual_estimate":total_annual,
            "quarterly_payment_due":quarterly_due,
            "note": "Simplified estimate using 2024 brackets for a single filer. Consult CPA.",
            "irc_citation": "IRC §1401 (SE tax), IRC §164(f) (SE deduction), Form 1040-ES",
        }
        try:
            path = generate_file("tax", "xlsx", result,
                                 filename=f"quarterly_estimate_Q{quarter}_{year}")
            result["file"] = path
            self.log.info("[tax] xlsx written → %s", path)
        except Exception as e:
            self.log.warning("[tax] xlsx generation failed: %s", e)
        return result

    def check_1099_thresholds(self, contractor_data: dict | None = None) -> dict:
        """Flag contractors at or near the $600 1099-NEC threshold."""
        data = contractor_data or self._contractor_ytd
        results = {
            "requires_1099":       {},
            "approaching_threshold": {},
            "below_threshold":     {},
        }
        for vendor, ytd in data.items():
            if ytd >= 600:
                results["requires_1099"][vendor] = ytd
            elif ytd >= 500:
                results["approaching_threshold"][vendor] = ytd
            else:
                results["below_threshold"][vendor] = ytd

        results["summary"] = (
            f"{len(results['requires_1099'])} contractor(s) require 1099-NEC. "
            f"{len(results['approaching_threshold'])} approaching $600 threshold."
        )
        return results

    def year_end_package(self, tax_year: int, contractor_data: dict | None = None) -> dict:
        """Compile Schedule C summary + 1099 list for CPA."""
        contractors_needing_1099 = {
            v: t for v, t in (contractor_data or self._contractor_ytd).items()
            if t >= 600
        }
        data = {
            "tax_year":   tax_year,
            "filing":     "Schedule C (Form 1040) — Single-member LLC",
            "schedule_c_sections": {
                "gross_income_line1":         "Pull from QuickBooks revenue account",
                "contract_labor_line11":      f"{len(contractors_needing_1099)} contractors — see 1099 list",
                "advertising_line8":          "Pull from QB 6050",
                "office_expense_line18":      "Pull from QB 6020",
                "legal_professional_line17":  "Pull from QB 6070",
                "utilities_line25":           "Pull from QB 6060",
                "other_expenses_line22":      "Pull from QB 6040 + 6099",
            },
            "contractors_requiring_1099": contractors_needing_1099,
            "action_items": [
                "Collect W-9 for any contractor missing EIN/SSN",
                "File 1099-NEC by January 31",
                "Review home office deduction eligibility",
                "Confirm SEP-IRA contribution before tax deadline",
            ],
            "status": "Pending QuickBooks data pull — QB MCP connection required",
        }
        try:
            path = generate_file("tax", "docx", data,
                                 filename=f"year_end_package_{tax_year}")
            data["file"] = path
            self.log.info("[tax] docx written → %s", path)
        except Exception as e:
            self.log.warning("[tax] docx generation failed: %s", e)
        return data

    def update_contractor_tracker(
        self,
        vendor: str,
        amount: float,
        date: str = "",
        ein_ssn: str = "",
    ) -> dict:
        """Update Google Sheets 1099 contractor tracker."""
        import gspread
        from google.oauth2.service_account import Credentials

        sheet_id   = os.getenv("GOOGLE_SHEETS_ID")
        creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
        if not sheet_id or not creds_path:
            self.log.warning("[tax] Sheets not configured — tracker update skipped")
            self._contractor_ytd[vendor] = self._contractor_ytd.get(vendor, 0.0) + amount
            return {"updated": False, "reason": "Google Sheets not configured"}

        try:
            creds = Credentials.from_service_account_file(
                creds_path,
                scopes=["https://www.googleapis.com/auth/spreadsheets"],
            )
            gc  = gspread.authorize(creds)
            ws  = gc.open_by_key(sheet_id).worksheet("1099_tracker")
            self._contractor_ytd[vendor] = self._contractor_ytd.get(vendor, 0.0) + amount
            ytd = self._contractor_ytd[vendor]
            ws.append_row([vendor, amount, date, ein_ssn, ytd, "YES" if ytd >= 600 else "NO"])
            return {"updated": True, "vendor": vendor, "ytd_total": ytd, "1099_required": ytd >= 600}
        except Exception as exc:
            self.log.error("[tax] Sheets tracker error: %s", exc)
            return {"updated": False, "error": str(exc)}

    # -----------------------------------------------------------------------
    # Main run — Python executes, Claude summarises once
    # -----------------------------------------------------------------------

    def run(self, task: str, context: dict | None = None) -> dict:
        task_l = task.lower()
        ctx    = context or {}

        if "quarterly" in task_l or "estimate" in task_l:
            ytd_rev = float(ctx.get("ytd_revenue", ctx.get("revenue", 0)))
            ytd_exp = float(ctx.get("ytd_expenses", ctx.get("expenses", 0)))
            quarter = int(ctx.get("quarter", 1))
            data    = self.quarterly_estimate(ytd_rev, ytd_exp, quarter)
            summary = self._claude_once(
                f"Quarterly tax estimate calculated:\n{json.dumps(data, indent=2, default=str)}\n\n"
                "Write a concise plain English summary of the estimate and what the business owner should do next."
            )
            return {"agent": "tax", "output": summary, "confidence": 90, "flags": [], "error": None}

        if "year_end" in task_l or "year-end" in task_l or "schedule c" in task_l:
            import datetime
            data    = self.year_end_package(datetime.date.today().year)
            summary = self._claude_once(
                f"Year-end tax package compiled:\n{json.dumps(data, indent=2, default=str)[:2000]}\n\n"
                "Summarise the key items and action items for the CPA."
            )
            return {"agent": "tax", "output": summary, "confidence": 85, "flags": [], "error": None}

        if "review" in task_l or "transaction" in task_l:
            txn  = ctx.get("transaction", {})
            data = self.review_transaction(txn) if txn else {"note": "No transaction provided"}
            summary = self._claude_once(
                f"Transaction tax review:\n{json.dumps(data, indent=2, default=str)}\n\n"
                "Summarise the tax implications and any required actions."
            )
            return {"agent": "tax", "output": summary, "confidence": 88, "flags": [], "error": None}

        if "1099" in task_l or "contractor" in task_l or "threshold" in task_l:
            data    = self.check_1099_thresholds(ctx.get("contractor_data"))
            summary = self._claude_once(
                f"1099 threshold check results:\n{json.dumps(data, indent=2, default=str)}\n\n"
                "Summarise which contractors require 1099s and what actions are needed."
            )
            return {"agent": "tax", "output": summary, "confidence": 88, "flags": [], "error": None}

        # Default: Claude analyses the task directly
        prompt = (f"Context:\n{json.dumps(ctx, indent=2)}\n\n" if ctx else "") + f"Task: {task}"
        output = self._claude_once(prompt)
        validation = self.validate(output)
        return {
            "agent": "tax", "output": output,
            "confidence": validation.get("confidence", 0),
            "flags": validation.get("issues", []), "error": None,
        }
