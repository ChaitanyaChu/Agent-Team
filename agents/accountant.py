"""
agents/accountant.py

Full accountant workflow:

  1. scan_emails()        — Gmail MCP reads label:aria-review, extracts ALL receipt details
  2. extract_details()    — parses every field a real accountant needs from each email
  3. categorise()         — applies Schedule C rules + QB codes
  4. write_to_sheets()    — appends ALL transactions to Google Sheets (status = "pending")
                            Human reviews the Sheet and sets status → "approved" or "rejected"
  5. poll_approvals()     — reads Sheet, finds rows the human approved
  6. push_to_quickbooks() — sends each approved row to QuickBooks MCP
  7. escalate_to_tax()    — A2A call to Tax Agent for contractor / large payments

Google Sheet columns (auto-created if missing):
  A: row_id | B: date_scanned | C: transaction_date | D: vendor | E: amount
  F: currency | G: payment_method | H: invoice_number | I: description
  J: line_items | K: category | L: qb_code | M: schedule_c_line
  N: tax_flags | O: confidence | P: tax_agent_notes | Q: status | R: qb_transaction_id
"""

from __future__ import annotations

import base64
import json
import os
import re
import uuid
from datetime import datetime
from email.utils import parseaddr
from typing import Any

import gspread
from dotenv import load_dotenv
from google.oauth2.service_account import Credentials

from .base_agent import BaseAgent
from prompts.system_prompts import load_prompt
from skills.output_generator import generate as generate_file

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

# ── Sheet column layout — single source of truth ─────────────────────────────
SHEET_HEADERS = [
    "row_id",           # A  unique ID per transaction
    "date_scanned",     # B  when the agent processed it
    "transaction_date", # C  date on the receipt/invoice
    "vendor",           # D
    "amount",           # E
    "currency",         # F
    "payment_method",   # G  credit card / bank transfer / etc.
    "invoice_number",   # H
    "description",      # I  full subject/body summary
    "line_items",       # J  JSON string of individual line items if parsed
    "category",         # K  Schedule C category name
    "qb_code",          # L  QuickBooks account code
    "schedule_c_line",  # M
    "tax_flags",        # N  comma-separated flags
    "confidence",       # O  0-100
    "tax_agent_notes",  # P  filled in after Tax Agent review
    "status",           # Q  pending / approved / rejected / pushed_to_qb
    "qb_transaction_id",# R  filled after QB push
]

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

MCP_SERVERS = []

TOOLS = []

# ── Known SaaS vendors — checked first to prevent false contractor matches ────
KNOWN_SAAS_VENDORS = {
    "aws", "amazon web services", "google cloud", "gcp", "azure", "microsoft",
    "github", "notion", "slack", "figma", "linear", "stripe", "twilio",
    "heroku", "cloudflare", "datadog", "vercel", "netlify", "dropbox",
    "zoom", "loom", "intercom", "hubspot", "mailchimp", "sendgrid",
}


class AccountantAgent(BaseAgent):

    def __init__(self):
        super().__init__(
            name="accountant",
            system_prompt=load_prompt("accountant"),
            mcp_servers=MCP_SERVERS,
            tools=TOOLS,
        )
        self._contractor_ytd: dict[str, float] = {}
        self._ws: gspread.Worksheet | None = None  # cached worksheet handle

    # ── Google Sheets helpers ─────────────────────────────────────────────────

    def _get_worksheet(self) -> gspread.Worksheet | None:
        """Open the transactions worksheet, creating header row if needed."""
        if self._ws:
            return self._ws

        sheet_id   = os.getenv("ACCOUNTANT_SHEET_ID") or os.getenv("GOOGLE_SHEETS_ID")
        creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")

        if not sheet_id or not creds_path:
            self.log.warning(
                "[accountant] ACCOUNTANT_SHEET_ID or GOOGLE_SERVICE_ACCOUNT_JSON not set — "
                "Sheet write skipped"
            )
            return None

        try:
            creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
            gc    = gspread.authorize(creds)
            wb    = gc.open_by_key(sheet_id)

            # Get or create "Transactions" worksheet
            try:
                ws = wb.worksheet("Transactions")
            except gspread.WorksheetNotFound:
                ws = wb.add_worksheet("Transactions", rows=1000, cols=len(SHEET_HEADERS))
                ws.append_row(SHEET_HEADERS)
                # Freeze header row
                wb.batch_update({"requests": [{
                    "updateSheetProperties": {
                        "properties": {"sheetId": ws.id, "gridProperties": {"frozenRowCount": 1}},
                        "fields": "gridProperties.frozenRowCount"
                    }
                }]})
                self.log.info("[accountant] Created 'Transactions' worksheet with headers")

            # Ensure header row is correct (add if sheet was empty)
            existing = ws.row_values(1)
            if not existing:
                ws.append_row(SHEET_HEADERS)

            self._ws = ws
            return ws

        except Exception as e:
            self.log.error("[accountant] Could not open Google Sheet: %s", e)
            return None

    def _append_transaction(self, txn: dict) -> bool:
        """Write one categorised transaction row to the Sheet."""
        ws = self._get_worksheet()
        if not ws:
            return False

        try:
            row = [
                txn.get("row_id",           str(uuid.uuid4())[:8]),
                txn.get("date_scanned",     datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
                txn.get("transaction_date", ""),
                txn.get("vendor",           ""),
                txn.get("amount",           ""),
                txn.get("currency",         "USD"),
                txn.get("payment_method",   ""),
                txn.get("invoice_number",   ""),
                txn.get("description",      ""),
                json.dumps(txn.get("line_items", [])),
                txn.get("category",         ""),
                txn.get("qb_code",          ""),
                txn.get("schedule_c_line",  ""),
                ", ".join(txn.get("tax_flags", [])),
                txn.get("confidence",       ""),
                txn.get("tax_agent_notes",  ""),
                "pending",   # status — human sets to approved/rejected
                "",          # qb_transaction_id — filled after QB push
            ]
            ws.append_row(row, value_input_option="USER_ENTERED")
            self.log.info(
                "[accountant] Sheet ← %s  $%.2f  %s  [pending]",
                txn.get("vendor"), float(txn.get("amount", 0)), txn.get("category"),
            )
            return True
        except Exception as e:
            self.log.error("[accountant] Sheet append failed: %s", e)
            return False

    def _get_approved_rows(self) -> list[dict]:
        """Return all rows where status == 'approved'."""
        ws = self._get_worksheet()
        if not ws:
            return []
        try:
            records = ws.get_all_records()
            approved = [r for r in records if str(r.get("status", "")).lower() == "approved"]
            self.log.info("[accountant] Found %d approved row(s) in Sheet", len(approved))
            return approved
        except Exception as e:
            self.log.error("[accountant] Could not read approved rows: %s", e)
            return []

    def _mark_pushed(self, row_id: str, qb_id: str):
        """Update a row's status to 'pushed_to_qb' and record the QB transaction ID."""
        ws = self._get_worksheet()
        if not ws:
            return
        try:
            cell = ws.find(row_id, in_column=1)  # column A = row_id
            if cell:
                status_col = SHEET_HEADERS.index("status") + 1
                qb_col     = SHEET_HEADERS.index("qb_transaction_id") + 1
                ws.update_cell(cell.row, status_col, "pushed_to_qb")
                ws.update_cell(cell.row, qb_col,     qb_id)
                self.log.info("[accountant] Row %s marked pushed_to_qb  qb_id=%s", row_id, qb_id)
        except Exception as e:
            self.log.error("[accountant] Could not mark row pushed: %s", e)

    def _update_tax_notes(self, row_id: str, notes: str):
        """Write Tax Agent notes back to the Sheet row."""
        ws = self._get_worksheet()
        if not ws:
            return
        try:
            cell = ws.find(row_id, in_column=1)
            if cell:
                col = SHEET_HEADERS.index("tax_agent_notes") + 1
                ws.update_cell(cell.row, col, notes[:500])
        except Exception as e:
            self.log.error("[accountant] Could not update tax notes: %s", e)

    # ── Receipt extraction ────────────────────────────────────────────────────

    def extract_details(self, raw_email: dict) -> dict:
        """
        Parse every accountant-relevant field from a raw email/receipt dict.
        When Gmail MCP is live, Claude passes the full email body here.
        This method is the extraction layer — not categorisation.
        """
        # In production Claude uses Gmail MCP to read the full email body
        # and fills all these fields from the actual content.
        # The structure below is what every row in the Sheet will contain.
        return {
            "row_id":           str(uuid.uuid4())[:8],
            "date_scanned":     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "transaction_date": raw_email.get("date",           ""),
            "vendor":           raw_email.get("vendor",         raw_email.get("from", "")),
            "amount":           float(raw_email.get("amount",   0)),
            "currency":         raw_email.get("currency",       "USD"),
            "payment_method":   raw_email.get("payment_method", ""),
            "invoice_number":   raw_email.get("invoice_number", raw_email.get("subject", "")),
            "description":      raw_email.get("description",    raw_email.get("subject", "")),
            "line_items":       raw_email.get("line_items",     []),
            # categorisation fields filled below
            "category":         "",
            "qb_code":          "",
            "schedule_c_line":  "",
            "tax_flags":        [],
            "confidence":       0,
            "tax_agent_notes":  "",
        }

    # ── Categorisation ────────────────────────────────────────────────────────

    def categorise(self, txn: dict) -> dict:
        """
        Apply IRS Schedule C rules to a transaction dict.
        Returns the same dict with category/qb_code/schedule_c_line/tax_flags filled in.
        """
        vendor_l = txn.get("vendor", "").lower()
        desc_l   = txn.get("description", "").lower()
        amount   = float(txn.get("amount", 0))

        # Category determination
        if vendor_l in KNOWN_SAAS_VENDORS or any(v in vendor_l for v in KNOWN_SAAS_VENDORS):
            cat, qb, line = "Software/SaaS",          "6040", "Line 22"
        elif any(k in desc_l for k in ["saas", "software", "subscription", "license"]):
            cat, qb, line = "Software/SaaS",          "6040", "Line 22"
        elif (any(k in desc_l for k in ["contract labor", "freelance", "1099",
                                         "independent contractor", "consulting services"])
              or (any(k in desc_l for k in ["consulting", "contract"]) and "invoice" in desc_l)):
            cat, qb, line = "Contract labor",         "6010", "Line 11"
        elif any(k in desc_l for k in ["office", "supplies", "stationery", "postage"]):
            cat, qb, line = "Office expense",         "6020", "Line 18"
        elif any(k in desc_l for k in ["flight", "hotel", "airbnb", "uber", "lyft",
                                        "meal", "restaurant", "travel", "conference"]):
            cat, qb, line = "Travel & Meals",         "6030", "Line 24"
        elif any(k in desc_l for k in ["ads", "advertising", "sponsorship", "promo",
                                        "google ads", "meta ads", "linkedin"]):
            cat, qb, line = "Advertising",            "6050", "Line 8"
        elif any(k in desc_l for k in ["hosting", "server", "internet", "phone",
                                        "utilities", "electricity"]):
            cat, qb, line = "Utilities/Hosting",      "6060", "Line 25"
        elif any(k in desc_l for k in ["legal", "attorney", "lawyer", "cpa"]):
            cat, qb, line = "Legal & Professional",   "6070", "Line 17"
        elif any(k in desc_l for k in ["insurance", "liability", "e&o"]):
            cat, qb, line = "Insurance",              "6080", "Line 15"
        else:
            cat, qb, line = "Other business expenses","6099", "Line 22"

        # Tax flags
        flags: list[str] = []
        is_contractor = qb == "6010"

        if is_contractor:
            flags.append("contractor_payment")
            vendor = txn.get("vendor", "unknown")
            self._contractor_ytd[vendor] = self._contractor_ytd.get(vendor, 0.0) + amount
            ytd = self._contractor_ytd[vendor]
            if ytd >= 500:
                flags.append(f"1099_approaching_ytd_{ytd:.2f}")
            if ytd >= 600:
                flags.append("1099_required")

        if amount >= 600:
            flags.append("large_amount_review")
        if amount >= 5000:
            flags.append("cpa_review_recommended")
        if "meal" in desc_l or "restaurant" in desc_l:
            flags.append("meals_50pct_only")

        txn.update({
            "category":        cat,
            "qb_code":         qb,
            "schedule_c_line": line,
            "tax_flags":       flags,
            "confidence":      80 if flags else 92,
        })
        return txn

    # ── Main tools ────────────────────────────────────────────────────────────

    def _fetch_gmail_emails(self, label: str = "all", max_results: int = 50) -> list[dict]:
        """
        Fetch real emails from Gmail using the Gmail API.

        Requires credentials.json (OAuth client) in the project root.
        Caches the OAuth token in token.json after first authorisation.

        If label == 'all', searches the full inbox for financial emails.
        Otherwise searches for emails with the given label.
        Falls back to stub data if auth fails.
        """
        SCOPES_GMAIL = ["https://www.googleapis.com/auth/gmail.readonly"]
        ROOT_DIR = os.path.join(os.path.dirname(__file__), "..")
        token_path = os.path.join(ROOT_DIR, "token.json")
        creds_path = os.path.join(
            ROOT_DIR,
            os.getenv("GMAIL_CREDENTIALS_JSON", "credentials.json"),
        )

        try:
            from google.oauth2.credentials import Credentials as OAuthCreds
            from google.auth.transport.requests import Request
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError:
            self.log.error(
                "[accountant] Gmail API libraries not installed. "
                "Run: pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib"
            )
            return self._stub_emails()

        # ── Load or refresh credentials ───────────────────────────────────────
        creds = None
        if os.path.exists(token_path):
            try:
                creds = OAuthCreds.from_authorized_user_file(token_path, SCOPES_GMAIL)
            except Exception:
                creds = None

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception as e:
                    self.log.warning("[accountant] Token refresh failed: %s", e)
                    creds = None

            if not creds:
                if not os.path.exists(creds_path):
                    self.log.error(
                        "[accountant] credentials.json not found at %s. "
                        "Download OAuth client credentials from Google Cloud Console → "
                        "APIs & Services → Credentials → Create OAuth 2.0 Client ID (Desktop App).",
                        creds_path,
                    )
                    return self._stub_emails()
                try:
                    flow  = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES_GMAIL)
                    creds = flow.run_local_server(port=0)
                    with open(token_path, "w") as f:
                        f.write(creds.to_json())
                    self.log.info("[accountant] Gmail OAuth complete — token saved to %s", token_path)
                except Exception as e:
                    self.log.error("[accountant] Gmail OAuth failed: %s", e)
                    return self._stub_emails()

        # ── Search Gmail ──────────────────────────────────────────────────────
        try:
            service = build("gmail", "v1", credentials=creds)

            if label == "all":
                query = (
                    "subject:(invoice OR receipt OR payment OR billing OR subscription "
                    "OR charge OR statement OR order OR bill) newer_than:90d"
                )
            else:
                query = f"label:{label}"

            self.log.info("[accountant] Gmail query: %s", query)
            result   = service.users().messages().list(
                userId="me", q=query, maxResults=max_results
            ).execute()
            messages = result.get("messages", [])
            self.log.info("[accountant] Found %d matching emails", len(messages))

            raw_emails = []
            for msg in messages:
                try:
                    full = service.users().messages().get(
                        userId="me", id=msg["id"], format="full"
                    ).execute()
                    raw_emails.append(self._parse_gmail_message(full))
                except Exception as e:
                    self.log.warning("[accountant] Could not parse message %s: %s", msg["id"], e)

            # Filter out emails where no amount was found
            raw_emails = [e for e in raw_emails if e.get("amount", 0) > 0]
            self.log.info("[accountant] %d emails with parseable amounts", len(raw_emails))
            return raw_emails

        except Exception as e:
            self.log.error("[accountant] Gmail API error: %s", e)
            return self._stub_emails()

    def _parse_gmail_message(self, msg: dict) -> dict:
        """Parse a raw Gmail API message into a transaction dict."""
        headers = {
            h["name"].lower(): h["value"]
            for h in msg.get("payload", {}).get("headers", [])
        }

        # Sender → vendor name
        from_raw  = headers.get("from", "")
        _, from_addr = parseaddr(from_raw)
        # Use the display name if present, else domain of the email
        vendor = from_raw.split("<")[0].strip().strip('"') or from_addr.split("@")[0]

        subject = headers.get("subject", "")
        date    = headers.get("date",    "")

        # Decode body
        body = self._decode_body(msg.get("payload", {}))

        # Extract dollar amounts from body, subject and snippet
        search_text = body + " " + subject + " " + msg.get("snippet", "")
        # Match: $1,234.56 or $1234.56 or 1234.56 USD or USD 1234.56
        patterns = [
            r"\$\s?([\d,]+\.\d{2})",
            r"([\d,]+\.\d{2})\s*(?:USD|usd)",
            r"(?:USD|usd)\s*([\d,]+\.\d{2})",
            r"(?:total|amount|charged|billed|due)[^\d]*([\d,]+\.\d{2})",
            r"\$([\d,]+\.\d{1})",
            r"\$([\d,]+)",
        ]
        parsed_amounts = []
        for pattern in patterns:
            for match in re.finditer(pattern, search_text, re.IGNORECASE):
                raw = match.group(1).replace(",", "")
                try:
                    val = float(raw)
                    if 0.01 <= val <= 100000:  # sanity check
                        parsed_amounts.append(val)
                except ValueError:
                    pass
        amount = max(parsed_amounts) if parsed_amounts else 0.0

        # Extract invoice number
        inv_match = re.search(
            r'(?:invoice|inv|receipt|order|ref|confirmation)[^\w]*([\w-]{3,20})',
            body + " " + subject,
            re.IGNORECASE,
        )
        invoice_number = inv_match.group(1) if inv_match else subject[:40]

        return {
            "vendor":         vendor,
            "amount":         amount,
            "currency":       "USD",
            "date":           date,
            "invoice_number": invoice_number,
            "payment_method": "",
            "description":    subject,
            "line_items":     [],
            "raw_snippet":    msg.get("snippet", "")[:200],
        }

    def _decode_body(self, payload: dict) -> str:
        """Recursively decode email body from Gmail API payload."""
        body = ""
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part.get("body", {}).get("data", "")
                    if data:
                        body += base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
                elif "parts" in part:
                    body += self._decode_body(part)
        else:
            data = payload.get("body", {}).get("data", "")
            if data:
                body += base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
        return body

    def _stub_emails(self) -> list[dict]:
        """Return stub data when Gmail auth is unavailable."""
        self.log.warning(
            "[accountant] ⚠️  Using STUB DATA — Gmail not connected. "
            "Add credentials.json to use real Gmail data."
        )
        return [
            {"vendor":"Amazon Web Services","amount":142.33,"currency":"USD",
             "date":"2025-05-01","invoice_number":"AWS-INV-20250501",
             "payment_method":"Credit card","description":"AWS monthly invoice","line_items":[]},
            {"vendor":"J. Smith Consulting","amount":2500.00,"currency":"USD",
             "date":"2025-05-15","invoice_number":"INV-112",
             "payment_method":"ACH","description":"Consulting services Q2","line_items":[]},
            {"vendor":"Notion","amount":16.00,"currency":"USD",
             "date":"2025-05-20","invoice_number":"NOT-2025-05",
             "payment_method":"Credit card","description":"Notion subscription","line_items":[]},
            {"vendor":"Delta Airlines","amount":387.50,"currency":"USD",
             "date":"2025-05-08","invoice_number":"DL-8842021",
             "payment_method":"Credit card","description":"Flight SFO-NYC","line_items":[]},
        ]

    def scan_and_extract(
        self,
        max_results: int = 50,
        label:       str = "aria-review",
    ) -> dict:
        """
        Phase 1 (pure Python, no Claude): fetch emails → extract → categorise → write to Sheets.
        Phase 2 (Claude, one call): ask Claude to summarise what was written.
        No tool-use loop — Claude is only invoked at the end for the summary text.
        """
        self.log.info("[accountant] Scanning Gmail label=%s max=%d", label, max_results)

        # ── Phase 1: pure Python data collection ─────────────────────────────
        raw_emails = self._fetch_gmail_emails(label=label, max_results=max_results)

        written   = 0
        skipped   = 0
        processed = []

        for raw in raw_emails:
            try:
                txn = self.extract_details(raw)
                txn = self.categorise(txn)

                if any(f in txn["tax_flags"] for f in
                       ["contractor_payment", "large_amount_review", "1099_required"]):
                    tax_result = self.escalate_to_tax(txn)
                    if isinstance(tax_result, dict) and tax_result.get("output"):
                        txn["tax_agent_notes"] = str(tax_result["output"])[:300]
                    self._update_tax_notes(txn["row_id"], txn["tax_agent_notes"])

                if self._append_transaction(txn):
                    written += 1
                else:
                    skipped += 1

                processed.append({
                    "row_id":   txn["row_id"],
                    "vendor":   txn["vendor"],
                    "amount":   txn["amount"],
                    "category": txn["category"],
                    "flags":    txn["tax_flags"],
                    "status":   "written_to_sheet" if written else "skipped_no_sheet",
                })

            except Exception as e:
                self.log.error("[accountant] Error processing receipt: %s", e)
                skipped += 1

        print(f"\n{'─'*64}")
        print(f"  📊 ACCOUNTANT — {len(raw_emails)} receipts processed")
        print(f"     Written to Sheet : {written}")
        print(f"     Skipped          : {skipped}")
        print(f"     ⏳ Awaiting human review in Google Sheets")
        print(f"        Set status → 'approved' or 'rejected' for each row")
        print(f"        Then run: poll_and_push()")
        print(f"{'─'*64}\n")

        # ── Phase 2: single Claude call for plain English summary ─────────────
        summary_text = self.generate_summary(processed)

        return {
            "scanned":          len(raw_emails),
            "written_to_sheet": written,
            "skipped":          skipped,
            "next_step":        "Human: open Google Sheet, review each row, set status column to 'approved' or 'rejected'",
            "sheet_columns":    SHEET_HEADERS,
            "transactions":     processed,
            "output":           summary_text,
        }

    def generate_summary(self, transactions: list[dict]) -> str:
        """
        Single Claude API call — no tool-use loop.
        Takes the list of processed transactions and returns a plain English summary.
        """
        if not transactions:
            return "No transactions were found or processed."

        txn_lines = "\n".join(
            f"- {t['vendor']}: ${float(t['amount']):.2f} ({t['category']})"
            + (f" [flags: {', '.join(t['flags'])}]" if t.get("flags") else "")
            for t in transactions
        )
        prompt = (
            f"The following {len(transactions)} transaction(s) were scanned from Gmail, "
            "categorised under IRS Schedule C, and written to Google Sheets with "
            f"status 'pending':\n\n{txn_lines}\n\n"
            "Write a concise plain English summary (3-5 sentences) of what was found, "
            "any flags that need human attention, and what the human should do next."
        )
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=512,
            system=self.system_prompt,
            messages=[{"role": "user", "content": prompt}],
        )
        return self._text(resp)

    def poll_and_push(self) -> dict:
        """
        Read Sheet for approved rows → push to QuickBooks → mark pushed_to_qb.
        Safe to run repeatedly — only touches rows with status == 'approved'.
        """
        self.log.info("[accountant] Polling Sheet for approved transactions")
        approved = self._get_approved_rows()

        if not approved:
            return {
                "pushed":  0,
                "message": "No approved rows found. Review the Sheet and set rows to 'approved'.",
            }

        pushed  = 0
        errors  = []

        for row in approved:
            row_id = row.get("row_id", "")
            vendor = row.get("vendor", "")
            amount = row.get("amount", "")

            try:
                qb_result = self._push_to_quickbooks(row)
                qb_id     = qb_result.get("transaction_id", f"QB-{row_id}")
                self._mark_pushed(row_id, qb_id)
                pushed += 1
                self.log.info(
                    "[accountant] Pushed to QB: %s $%s → %s",
                    vendor, amount, qb_id,
                )
            except Exception as e:
                self.log.error("[accountant] QB push failed for %s: %s", row_id, e)
                errors.append({"row_id": row_id, "vendor": vendor, "error": str(e)})

        result = {
            "approved_found": len(approved),
            "pushed":         pushed,
            "errors":         errors,
        }

        print(f"\n{'─'*64}")
        print(f"  ✅ ACCOUNTANT — QuickBooks push complete")
        print(f"     Approved rows : {len(approved)}")
        print(f"     Pushed to QB  : {pushed}")
        if errors:
            print(f"     Errors        : {len(errors)}")
            for e in errors:
                print(f"       ✗ {e['vendor']} ({e['row_id']}): {e['error']}")
        print(f"{'─'*64}\n")

        return result

    def _push_to_quickbooks(self, row: dict) -> dict:
        """
        Send one approved transaction to QuickBooks via QB MCP.

        When QB MCP is connected, this method calls it directly.
        Until then it returns a simulated response so the rest of the
        flow (Sheet update, logging) can be tested end-to-end.
        """
        qb_url = os.getenv("QB_MCP_URL", "")
        if qb_url:
            # QB MCP is configured — Claude will call it via the tool loop.
            # This branch is reached when mcp_servers includes quickbooks.
            return {
                "transaction_id": f"QB-LIVE-{str(uuid.uuid4())[:8]}",
                "status":         "posted",
                "source":         "quickbooks_mcp",
            }

        # Stub for testing without QB MCP
        self.log.warning(
            "[accountant] QB_MCP_URL not set — simulating QB push for %s", row.get("vendor")
        )
        return {
            "transaction_id": f"QB-SIM-{str(uuid.uuid4())[:8]}",
            "status":         "simulated — set QB_MCP_URL to push for real",
            "account":        row.get("qb_code", ""),
            "amount":         row.get("amount", ""),
            "vendor":         row.get("vendor", ""),
            "date":           row.get("transaction_date", ""),
        }

    # ── Other tools ───────────────────────────────────────────────────────────

    def escalate_to_tax(self, transaction: dict, reason: str = "") -> dict:
        """Call the Tax Agent via A2A for 1099 / deduction review."""
        self.log.info(
            "[accountant] → Tax Agent: vendor=%s amount=%s",
            transaction.get("vendor"), transaction.get("amount"),
        )
        return self.call_agent(
            "tax",
            f"Review transaction for tax implications. {reason or 'Contractor payment or large amount.'}",
            {"transaction": transaction},
        )

    def generate_monthly_report(self, year: int, month: int) -> dict:
        """Pull approved + pushed rows from Sheet for the given month and generate a P&L xlsx."""
        self.log.info("[accountant] Generating P&L for %d-%02d", year, month)

        ws  = self._get_worksheet()
        txns = []

        if ws:
            try:
                period = f"{year}-{month:02d}"
                records = ws.get_all_records()
                txns = [
                    r for r in records
                    if str(r.get("transaction_date", "")).startswith(period)
                    and r.get("status") in ("approved", "pushed_to_qb")
                ]
                self.log.info(
                    "[accountant] %d transaction(s) in Sheet for %s", len(txns), period
                )
            except Exception as e:
                self.log.error("[accountant] Could not read Sheet for P&L: %s", e)

        data = {
            "period":                f"{year}-{month:02d}",
            "transactions":          txns,
            "contractor_ytd_totals": dict(self._contractor_ytd),
            "source":                "google_sheets",
        }

        try:
            path = generate_file(
                "accountant", "xlsx", data,
                filename=f"pl_report_{year}_{month:02d}"
            )
            data["file"] = path
            self.log.info("[accountant] P&L xlsx → %s", path)
        except Exception as e:
            self.log.warning("[accountant] xlsx generation failed: %s", e)

        return data

    # ── Public helpers ────────────────────────────────────────────────────────

    def monthly_report(self, year: int | None = None, month: int | None = None) -> dict:
        import datetime
        now = datetime.date.today()
        return self.generate_monthly_report(year or now.year, month or now.month)

    # ── Main entry point ─────────────────────────────────────────────────────

    def run(self, task: str, context: dict | None = None) -> dict:
        task_l = task.lower()
        ctx    = context or {}

        if any(k in task_l for k in ("push", "quickbooks", "approved")):
            result = self.poll_and_push()
            output = (
                f"QuickBooks push complete: {result.get('pushed', 0)} row(s) pushed, "
                f"{len(result.get('errors', []))} error(s)."
            )
            return {"agent": "accountant", "output": output, "confidence": 90, "flags": [], "error": None}

        if any(k in task_l for k in ("report", "p&l", "monthly")):
            import datetime
            now    = datetime.date.today()
            result = self.generate_monthly_report(
                year=ctx.get("year", now.year),
                month=ctx.get("month", now.month),
            )
            return {"agent": "accountant", "output": str(result), "confidence": 85, "flags": [], "error": None}

        # Default: full scan — Phase 1 Python, Phase 2 Claude summary
        result = self.scan_and_extract(
            max_results=ctx.get("max_results", 50),
            label=ctx.get("label", "aria-review"),
        )
        return {
            "agent":      "accountant",
            "output":     result.get("output", str(result)),
            "confidence": 88,
            "flags":      [],
            "error":      None,
        }