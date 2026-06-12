"""
skills/output_generator.py

Generates real .xlsx, .docx, and .pptx files from agent output data.
Each agent calls generate(agent_name, output_type, data, filename) after its run.
Files are written to outputs/ in the project root.

Follows the exact conventions from:
  /mnt/skills/public/xlsx/SKILL.md
  /mnt/skills/public/docx/SKILL.md
  /mnt/skills/public/pptx/SKILL.md
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import textwrap
from datetime import datetime
from pathlib import Path
from typing import Any

log = logging.getLogger("output_generator")

ROOT    = Path(__file__).parent.parent
OUTDIR  = ROOT / "outputs"
SCRIPTS = Path("/mnt/skills/public")
OUTDIR.mkdir(exist_ok=True)


def _ts() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def generate(
    agent_name: str,
    output_type: str,          # "xlsx" | "docx" | "pptx"
    data: dict,
    filename: str | None = None,
) -> str:
    """
    Main entry point. Returns the absolute path of the generated file.

    agent_name  : "accountant" | "tax" | "pm" | "marketing" | "developer" | "manager"
    output_type : "xlsx" | "docx" | "pptx"
    data        : structured dict from the agent's method
    filename    : optional override (without extension)
    """
    fname = filename or f"{agent_name}_{output_type}_{_ts()}"
    out   = str(OUTDIR / f"{fname}.{output_type}")

    log.info("[output_generator] %s → %s", agent_name, out)

    try:
        if output_type == "xlsx":
            _make_xlsx(agent_name, data, out)
        elif output_type == "docx":
            _make_docx(agent_name, data, out)
        elif output_type == "pptx":
            _make_pptx(agent_name, data, out)
        else:
            raise ValueError(f"Unknown output_type: {output_type}")

        log.info("[output_generator] ✓ %s", out)
        return out
    except Exception as exc:
        log.error("[output_generator] ✗ %s: %s", out, exc)
        raise


# ─────────────────────────────────────────────────────────────────────────────
# XLSX  (openpyxl — follows xlsx/SKILL.md conventions)
# ─────────────────────────────────────────────────────────────────────────────

def _make_xlsx(agent_name: str, data: dict, out: str):
    import openpyxl
    from openpyxl.styles import (
        Font, PatternFill, Alignment, Border, Side, numbers
    )
    from openpyxl.utils import get_column_letter

    # ── shared style helpers ──────────────────────────────────────────────────
    BLUE_FONT   = Font(name="Arial", color="0000FF", bold=False)   # hardcoded inputs
    BLACK_FONT  = Font(name="Arial", color="000000")               # formulas
    HEADER_FONT = Font(name="Arial", bold=True, color="FFFFFF", size=11)
    HEADER_FILL = PatternFill("solid", start_color="1F4E79")       # dark navy header
    YELLOW_FILL = PatternFill("solid", start_color="FFFF00")       # key assumptions
    TOTAL_FILL  = PatternFill("solid", start_color="D6E4F0")
    THIN        = Side(style="thin", color="CCCCCC")
    BORDER      = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
    CURRENCY_FMT = '$#,##0.00_);[Red]($#,##0.00)'
    PCT_FMT      = '0.0%'

    def hdr(ws, row: int, cols: list[str]):
        for c, val in enumerate(cols, 1):
            cell = ws.cell(row=row, column=c, value=val)
            cell.font  = HEADER_FONT
            cell.fill  = HEADER_FILL
            cell.alignment = Alignment(horizontal="center")
            cell.border = BORDER

    def money(ws, row: int, col: int, value, formula: str | None = None):
        cell = ws.cell(row=row, column=col, value=formula or value)
        cell.number_format = CURRENCY_FMT
        cell.font   = BLACK_FONT if formula else BLUE_FONT
        cell.border = BORDER
        return cell

    def txt(ws, row: int, col: int, value, bold=False):
        cell = ws.cell(row=row, column=col, value=value)
        cell.font   = Font(name="Arial", bold=bold)
        cell.border = BORDER
        return cell

    wb = openpyxl.Workbook()

    # ── route to agent-specific builder ──────────────────────────────────────
    if agent_name == "accountant":
        _xlsx_accountant(wb, data, hdr, money, txt, TOTAL_FILL, YELLOW_FILL, BLACK_FONT)
    elif agent_name == "tax":
        _xlsx_tax(wb, data, hdr, money, txt, TOTAL_FILL, YELLOW_FILL, BLACK_FONT)
    elif agent_name == "manager":
        _xlsx_manager(wb, data, hdr, money, txt, TOTAL_FILL)
    else:
        _xlsx_generic(wb, agent_name, data, hdr, txt)

    # Remove default empty sheet if extra sheets were added
    if len(wb.sheetnames) > 1 and "Sheet" in wb.sheetnames:
        del wb["Sheet"]

    wb.save(out)
    _recalc(out)


def _xlsx_accountant(wb, data, hdr, money, txt, TOTAL_FILL, YELLOW_FILL, BLACK_FONT):
    """P&L + Transactions + 1099 Tracker tabs."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment

    # ── Tab 1: Transactions ───────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Transactions"
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 14
    ws.column_dimensions["D"].width = 24
    ws.column_dimensions["E"].width = 10
    ws.column_dimensions["F"].width = 10
    ws.column_dimensions["G"].width = 18
    ws.column_dimensions["H"].width = 30

    hdr(ws, 1, ["Vendor", "Date", "Amount ($)", "Category", "QB Code",
                "Sched. C", "Flags", "Notes"])

    transactions = data.get("transactions", data.get("sample_transactions", []))
    for i, t in enumerate(transactions, start=2):
        txt(ws, i, 1, t.get("vendor", ""))
        txt(ws, i, 2, t.get("date", ""))
        money(ws, i, 3, t.get("amount", 0))
        txt(ws, i, 4, t.get("category", ""))
        txt(ws, i, 5, t.get("qb_code", ""))
        txt(ws, i, 6, t.get("schedule_c_line", ""))
        flags = t.get("flags", [])
        txt(ws, i, 7, ", ".join(flags) if flags else "")
        txt(ws, i, 8, t.get("description", ""))

    # Total row
    last = len(transactions) + 1
    total_row = last + 2
    cell = ws.cell(row=total_row, column=1, value="TOTAL")
    cell.font = Font(name="Arial", bold=True)
    for col in range(1, 9):
        ws.cell(row=total_row, column=col).fill = TOTAL_FILL
    if transactions:
        amt = ws.cell(row=total_row, column=3,
                      value=f"=SUM(C2:C{last})")
        amt.number_format = '$#,##0.00_);[Red]($#,##0.00)'
        amt.font = Font(name="Arial", bold=True, color="000000")

    # ── Tab 2: P&L Summary ───────────────────────────────────────────────────
    pl = wb.create_sheet("P&L Summary")
    pl.column_dimensions["A"].width = 28
    pl.column_dimensions["B"].width = 16

    period = data.get("period", datetime.now().strftime("%Y-%m"))
    pl["A1"] = f"P&L Summary — {period}"
    pl["A1"].font = Font(name="Arial", size=14, bold=True)

    categories = {}
    for t in transactions:
        cat = t.get("category", "Other")
        categories[cat] = categories.get(cat, 0) + t.get("amount", 0)

    hdr(pl, 3, ["Category", "Amount ($)"])
    row = 4
    for cat, amt in categories.items():
        pl.cell(row=row, column=1, value=cat).font = Font(name="Arial")
        c = pl.cell(row=row, column=2, value=amt)
        c.number_format = '$#,##0.00_);[Red]($#,##0.00)'
        c.font = Font(name="Arial", color="0000FF")
        row += 1
    # Total formula
    if row > 4:
        pl.cell(row=row+1, column=1, value="TOTAL EXPENSES").font = Font(name="Arial", bold=True)
        tot = pl.cell(row=row+1, column=2, value=f"=SUM(B4:B{row-1})")
        tot.number_format = '$#,##0.00_);[Red]($#,##0.00)'
        tot.font = Font(name="Arial", bold=True, color="000000")
        pl.cell(row=row+1, column=2).fill = TOTAL_FILL

    # ── Tab 3: 1099 Tracker ──────────────────────────────────────────────────
    tracker = wb.create_sheet("1099 Tracker")
    tracker.column_dimensions["A"].width = 24
    tracker.column_dimensions["B"].width = 14
    tracker.column_dimensions["C"].width = 14
    tracker.column_dimensions["D"].width = 12

    hdr(tracker, 1, ["Contractor", "YTD Total ($)", "1099 Required?", "W-9 on File?"])
    contractors = data.get("contractor_ytd_totals", {})
    for i, (vendor, ytd) in enumerate(contractors.items(), start=2):
        txt(tracker, i, 1, vendor)
        money(tracker, i, 2, ytd)
        req = "YES ⚠️" if ytd >= 600 else "Tracking"
        tracker.cell(row=i, column=3, value=req).font = Font(
            name="Arial", color="FF0000" if ytd >= 600 else "000000"
        )
        txt(tracker, i, 4, "Pending")
    if not contractors:
        txt(tracker, 2, 1, "No contractor payments this period")


def _xlsx_tax(wb, data, hdr, money, txt, TOTAL_FILL, YELLOW_FILL, BLACK_FONT):
    """Quarterly estimate tab + contractor threshold tab."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    ws = wb.active
    ws.title = "Quarterly Estimate"
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 18

    ws["A1"] = "Quarterly Estimated Tax — Form 1040-ES"
    ws["A1"].font = Font(name="Arial", size=14, bold=True)
    ws["A3"] = "INPUTS (blue = change these)"
    ws["A3"].font = Font(name="Arial", bold=True)

    from openpyxl.styles import Border, Side
    THIN   = Side(style="thin", color="CCCCCC")
    BORDER = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)

    fields = [
        ("YTD Revenue ($)",          data.get("ytd_revenue", 0),       True),
        ("YTD Expenses ($)",          data.get("ytd_expenses", 0),      True),
        ("Quarter",                   data.get("quarter", 1),           True),
        ("Standard Deduction ($)",    14600,                            True),
    ]
    row = 4
    for label, val, is_input in fields:
        ws.cell(row=row, column=1, value=label).font = Font(name="Arial")
        ws.cell(row=row, column=1).border = BORDER
        c = ws.cell(row=row, column=2, value=val)
        c.font = Font(name="Arial", color="0000FF" if is_input else "000000")
        c.border = BORDER
        if "($)" in label:
            c.number_format = '$#,##0.00_);[Red]($#,##0.00)'
        if is_input:
            ws.cell(row=row, column=2).fill = YELLOW_FILL
        row += 1

    ws["A9"]  = "CALCULATED RESULTS"
    ws["A9"].font = Font(name="Arial", bold=True)

    results = [
        ("Net Business Income ($)",       f"=B4-B5"),
        ("SE Tax Base (×0.9235)",          f"=(B4-B5)*0.9235"),
        ("SE Tax (×0.153)",                f"=(B4-B5)*0.9235*0.153"),
        ("SE Deduction (50% of SE Tax)",   f"=(B4-B5)*0.9235*0.153*0.5"),
        ("Taxable Income ($)",             f"=MAX(0,B4-B5-(B4-B5)*0.9235*0.153*0.5-B7)"),
        ("Estimated Income Tax ($)",       f"=IF(B14<=11600,B14*0.10,IF(B14<=47150,1160+(B14-11600)*0.12,IF(B14<=100525,5426+(B14-47150)*0.22,17168.5+(B14-100525)*0.24)))"),
        ("Total Annual Tax ($)",           f"=B12+B15"),
        ("Quarterly Payment Due ($)",      f"=B16/4"),
    ]
    row = 10
    for label, formula in results:
        ws.cell(row=row, column=1, value=label).font = Font(name="Arial")
        ws.cell(row=row, column=1).border = BORDER
        c = ws.cell(row=row, column=2, value=formula)
        c.font = BLACK_FONT
        c.number_format = '$#,##0.00_);[Red]($#,##0.00)'
        c.border = BORDER
        if label == "Quarterly Payment Due ($)":
            c.fill = TOTAL_FILL
            c.font = Font(name="Arial", bold=True, color="000000")
        row += 1

    ws.cell(row=row+1, column=1, value="Due Date").font = Font(name="Arial")
    ws.cell(row=row+1, column=2, value=data.get("due_date", "TBD")).font = Font(name="Arial", bold=True, color="FF0000")
    ws.cell(row=row+2, column=1, value="Note").font = Font(name="Arial")
    ws.cell(row=row+2, column=2, value=data.get("note", "Consult CPA for final figures.")).font = Font(name="Arial", size=9, italic=True)

    # 1099 tracker sheet
    t = wb.create_sheet("1099 Thresholds")
    t.column_dimensions["A"].width = 24
    t.column_dimensions["B"].width = 14
    t.column_dimensions["C"].width = 16

    hdr(t, 1, ["Contractor", "YTD Total ($)", "1099 Required?"])
    contractors = data.get("contractors_requiring_1099", {})
    i = 2
    for vendor, ytd in contractors.items():
        txt(t, i, 1, vendor)
        money(t, i, 2, ytd)
        c = t.cell(row=i, column=3, value="YES — File by Jan 31")
        c.font = Font(name="Arial", color="FF0000", bold=True)
        i += 1
    if not contractors:
        txt(t, 2, 1, "No contractors at or above $600 threshold")


def _xlsx_manager(wb, data, hdr, money, txt, TOTAL_FILL):
    """Team output summary spreadsheet."""
    ws = wb.active
    ws.title = "Team Summary"
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 60
    ws.column_dimensions["C"].width = 14

    from openpyxl.styles import Font
    ws["A1"] = "Manager Agent — Team Output Summary"
    ws["A1"].font = Font(name="Arial", size=14, bold=True)
    ws["A2"] = f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}"
    ws["A2"].font = Font(name="Arial", size=9, italic=True)

    hdr(ws, 4, ["Agent", "Output Summary", "Confidence"])
    row = 5
    per_agent = data.get("per_agent", {})
    for agent, output in per_agent.items():
        txt(ws, row, 1, agent.title())
        summary = str(output)[:500] if isinstance(output, str) else str(output.get("output", ""))[:500]
        c = ws.cell(row=row, column=2, value=summary)
        c.alignment = __import__("openpyxl.styles", fromlist=["Alignment"]).Alignment(wrap_text=True)
        ws.row_dimensions[row].height = 60
        conf = output.get("confidence", "") if isinstance(output, dict) else ""
        txt(ws, row, 3, f"{conf}%" if conf else "")
        row += 1


def _xlsx_generic(wb, agent_name, data, hdr, txt):
    """Fallback: dump data dict as key/value sheet."""
    ws = wb.active
    ws.title = agent_name.title()
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 50
    hdr(ws, 1, ["Field", "Value"])
    row = 2
    for k, v in data.items():
        txt(ws, row, 1, str(k))
        txt(ws, row, 2, str(v)[:200])
        row += 1


def _recalc(path: str):
    """Run recalc.py if available to evaluate Excel formulas."""
    recalc = SCRIPTS / "xlsx" / "scripts" / "recalc.py"
    if recalc.exists():
        try:
            env = os.environ.copy()
            env['NODE_PATH'] = os.path.join(ROOT, 'node_modules')
            result = subprocess.run(
                ["python3", str(recalc), path, "30"],
                capture_output=True, text=True, timeout=60, env=env
            )
            log.debug("[output_generator] recalc: %s", result.stdout.strip())
        except Exception as e:
            log.warning("[output_generator] recalc skipped: %s", e)


# ─────────────────────────────────────────────────────────────────────────────
# DOCX  (docx npm package via Node.js — follows docx/SKILL.md conventions)
# ─────────────────────────────────────────────────────────────────────────────

def _make_docx(agent_name: str, data: dict, out: str):
    """Generate a .docx by writing a Node.js script and executing it."""

    if agent_name == "pm":
        js = _docx_prd(data, out)
    elif agent_name == "tax":
        js = _docx_tax_memo(data, out)
    elif agent_name == "developer":
        js = _docx_code_review(data, out)
    elif agent_name == "manager":
        js = _docx_team_report(data, out)
    else:
        js = _docx_generic(agent_name, data, out)

    _run_node(js, out)


def _run_node(js_code: str, out: str):
    """Write JS to a temp file and execute with node."""
    import tempfile
    with tempfile.NamedTemporaryFile(suffix=".js", mode="w", delete=False) as f:
        f.write(js_code)
        tmp = f.name
    try:
        env = os.environ.copy()
        env['NODE_PATH'] = os.path.join(ROOT, 'node_modules')
        result = subprocess.run(
            ["node", tmp],
            capture_output=True, text=True, timeout=60, env=env
        )
        if result.returncode != 0:
            raise RuntimeError(f"node error: {result.stderr[:500]}")
        log.debug("[output_generator] node: %s", result.stdout.strip())
    finally:
        os.unlink(tmp)


def _docx_prd(data: dict, out: str) -> str:
    feature = data.get("feature_name", data.get("feature", "Feature"))
    brief   = data.get("brief", "")
    metric  = data.get("success_metric", "")
    stakeholders = data.get("stakeholders", [])
    template = data.get("template", {})

    sections_js = ""
    section_labels = {
        "1_problem_statement":  "1. Problem Statement",
        "2_success_metrics":    "2. Success Metrics",
        "3_user_stories":       "3. User Stories",
        "4_acceptance_criteria":"4. Acceptance Criteria",
        "5_out_of_scope":       "5. Out of Scope",
        "6_open_questions":     "6. Open Questions",
    }
    for key, label in section_labels.items():
        body = template.get(key, "TBD — fill in before dev starts")
        escaped = json.dumps(body)
        sections_js += f"""
        new Paragraph({{ heading: HeadingLevel.HEADING_2, children: [new TextRun({{ text: "{label}", bold: true }})] }}),
        new Paragraph({{ children: [new TextRun({{ text: {escaped} }})] }}),
        new Paragraph({{ children: [] }}),
"""

    stakeholder_str = ", ".join(stakeholders) if stakeholders else "TBD"
    out_esc = json.dumps(out)

    return f"""
const {{ Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell,
        HeadingLevel, AlignmentType, WidthType, BorderStyle, ShadingType }} = require('docx');
const fs = require('fs');

const BORDER = {{ style: BorderStyle.SINGLE, size: 1, color: "CCCCCC" }};
const BORDERS = {{ top: BORDER, bottom: BORDER, left: BORDER, right: BORDER }};

const doc = new Document({{
  styles: {{
    default: {{ document: {{ run: {{ font: "Arial", size: 24 }} }} }},
    paragraphStyles: [
      {{ id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 36, bold: true, font: "Arial", color: "1F4E79" }},
         paragraph: {{ spacing: {{ before: 300, after: 120 }}, outlineLevel: 0 }} }},
      {{ id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 28, bold: true, font: "Arial", color: "2E74B5" }},
         paragraph: {{ spacing: {{ before: 240, after: 80 }}, outlineLevel: 1 }} }},
    ]
  }},
  sections: [{{
    properties: {{
      page: {{ size: {{ width: 12240, height: 15840 }}, margin: {{ top: 1440, right: 1440, bottom: 1440, left: 1440 }} }}
    }},
    children: [
      new Paragraph({{ heading: HeadingLevel.HEADING_1, children: [new TextRun("Product Requirements Document")] }}),
      new Paragraph({{ heading: HeadingLevel.HEADING_1, children: [new TextRun({json.dumps(feature)})] }}),
      new Paragraph({{ children: [new TextRun({{ text: "Status: DRAFT  |  Stakeholders: {stakeholder_str}", italics: true, color: "666666" }})] }}),
      new Paragraph({{ children: [new TextRun({{ text: "Overview: {json.dumps(brief)[1:-1]}", size: 22 }})] }}),
      new Paragraph({{ children: [] }}),
      {sections_js}
    ]
  }}]
}});

Packer.toBuffer(doc).then(buf => fs.writeFileSync({out_esc}, buf));
"""


def _docx_tax_memo(data: dict, out: str) -> str:
    year      = data.get("tax_year", datetime.now().year)
    status    = data.get("status", "")
    items_js  = ""
    for k, v in data.get("schedule_c_sections", {}).items():
        label = k.replace("_", " ").title()
        items_js += f"""
        new Paragraph({{ children: [new TextRun({{ text: "  {label}: ", bold: true }}), new TextRun({json.dumps(str(v))})] }}),"""

    actions_js = ""
    for action in data.get("action_items", []):
        actions_js += f"""
        new Paragraph({{ numbering: {{ reference: "numbers", level: 0 }}, children: [new TextRun({json.dumps(action)})] }}),"""

    out_esc = json.dumps(out)
    return f"""
const {{ Document, Packer, Paragraph, TextRun, HeadingLevel, LevelFormat, AlignmentType }} = require('docx');
const fs = require('fs');

const doc = new Document({{
  numbering: {{ config: [
    {{ reference: "numbers", levels: [{{ level: 0, format: LevelFormat.DECIMAL, text: "%1.",
       alignment: AlignmentType.LEFT, style: {{ paragraph: {{ indent: {{ left: 720, hanging: 360 }} }} }} }}] }}
  ]}},
  styles: {{
    default: {{ document: {{ run: {{ font: "Arial", size: 24 }} }} }},
    paragraphStyles: [
      {{ id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 36, bold: true }}, paragraph: {{ outlineLevel: 0 }} }},
      {{ id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 28, bold: true }}, paragraph: {{ outlineLevel: 1 }} }},
    ]
  }},
  sections: [{{
    properties: {{ page: {{ size: {{ width: 12240, height: 15840 }}, margin: {{ top: 1440, right: 1440, bottom: 1440, left: 1440 }} }} }},
    children: [
      new Paragraph({{ heading: HeadingLevel.HEADING_1, children: [new TextRun("Year-End Tax Package — {year}")] }}),
      new Paragraph({{ children: [new TextRun({{ text: "Filing: US LLC — Schedule C (Form 1040)", italics: true }})] }}),
      new Paragraph({{ children: [new TextRun({{ text: "Prepared by: Tax Agent  |  Date: {datetime.now().strftime('%B %d, %Y')}", italics: true, color: "666666" }})] }}),
      new Paragraph({{ children: [] }}),
      new Paragraph({{ heading: HeadingLevel.HEADING_2, children: [new TextRun("Schedule C Summary")] }}),
      {items_js}
      new Paragraph({{ children: [] }}),
      new Paragraph({{ heading: HeadingLevel.HEADING_2, children: [new TextRun("Action Items Before Filing")] }}),
      {actions_js}
      new Paragraph({{ children: [] }}),
      new Paragraph({{ children: [new TextRun({{ text: {json.dumps(status)}, italics: true, color: "888888" }})] }}),
    ]
  }}]
}});
Packer.toBuffer(doc).then(buf => fs.writeFileSync({out_esc}, buf));
"""


def _docx_code_review(data: dict, out: str) -> str:
    pr_url  = data.get("pr_url", "N/A")
    focus   = data.get("focus", "all")
    out_esc = json.dumps(out)

    checklist = data.get("checklist", {})
    sections_js = ""
    for section, items in checklist.items():
        label = section.replace("_", " ").title()
        items_js = ""
        for item in items:
            items_js += f"""
        new Paragraph({{ numbering: {{ reference: "bullets", level: 0 }}, children: [new TextRun({json.dumps(item)})] }}),"""
        sections_js += f"""
      new Paragraph({{ heading: HeadingLevel.HEADING_2, children: [new TextRun("{label}")] }}),
      {items_js}
      new Paragraph({{ children: [] }}),"""

    return f"""
const {{ Document, Packer, Paragraph, TextRun, HeadingLevel, LevelFormat, AlignmentType }} = require('docx');
const fs = require('fs');

const doc = new Document({{
  numbering: {{ config: [
    {{ reference: "bullets", levels: [{{ level: 0, format: LevelFormat.BULLET, text: "•",
       alignment: AlignmentType.LEFT, style: {{ paragraph: {{ indent: {{ left: 720, hanging: 360 }} }} }} }}] }}
  ]}},
  styles: {{
    default: {{ document: {{ run: {{ font: "Arial", size: 24 }} }} }},
    paragraphStyles: [
      {{ id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 36, bold: true }}, paragraph: {{ outlineLevel: 0 }} }},
      {{ id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 28, bold: true }}, paragraph: {{ outlineLevel: 1 }} }},
    ]
  }},
  sections: [{{
    properties: {{ page: {{ size: {{ width: 12240, height: 15840 }}, margin: {{ top: 1440, right: 1440, bottom: 1440, left: 1440 }} }} }},
    children: [
      new Paragraph({{ heading: HeadingLevel.HEADING_1, children: [new TextRun("Code Review")] }}),
      new Paragraph({{ children: [new TextRun({{ text: "PR: {pr_url}", bold: true }})] }}),
      new Paragraph({{ children: [new TextRun({{ text: "Focus: {focus}  |  Reviewed: {datetime.now().strftime('%Y-%m-%d')}", italics: true, color: "666666" }})] }}),
      new Paragraph({{ children: [] }}),
      {sections_js}
    ]
  }}]
}});
Packer.toBuffer(doc).then(buf => fs.writeFileSync({out_esc}, buf));
"""


def _docx_team_report(data: dict, out: str) -> str:
    aggregated = data.get("aggregated", str(data))[:2000]
    out_esc    = json.dumps(out)
    body_esc   = json.dumps(aggregated)

    per_agent  = data.get("per_agent", {})
    agent_js   = ""
    for agent, output in per_agent.items():
        label  = agent.title()
        text   = str(output)[:400] if isinstance(output, str) else str(output.get("output", ""))[:400]
        agent_js += f"""
      new Paragraph({{ heading: HeadingLevel.HEADING_2, children: [new TextRun("{label}")] }}),
      new Paragraph({{ children: [new TextRun({json.dumps(text)})] }}),
      new Paragraph({{ children: [] }}),"""

    return f"""
const {{ Document, Packer, Paragraph, TextRun, HeadingLevel }} = require('docx');
const fs = require('fs');

const doc = new Document({{
  styles: {{
    default: {{ document: {{ run: {{ font: "Arial", size: 24 }} }} }},
    paragraphStyles: [
      {{ id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 36, bold: true }}, paragraph: {{ outlineLevel: 0 }} }},
      {{ id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
         run: {{ size: 28, bold: true }}, paragraph: {{ outlineLevel: 1 }} }},
    ]
  }},
  sections: [{{
    properties: {{ page: {{ size: {{ width: 12240, height: 15840 }}, margin: {{ top: 1440, right: 1440, bottom: 1440, left: 1440 }} }} }},
    children: [
      new Paragraph({{ heading: HeadingLevel.HEADING_1, children: [new TextRun("Team Output Report")] }}),
      new Paragraph({{ children: [new TextRun({{ text: "{datetime.now().strftime('%B %d, %Y')}", italics: true, color: "666666" }})] }}),
      new Paragraph({{ children: [] }}),
      new Paragraph({{ heading: HeadingLevel.HEADING_2, children: [new TextRun("Aggregated Summary")] }}),
      new Paragraph({{ children: [new TextRun({body_esc})] }}),
      new Paragraph({{ children: [] }}),
      new Paragraph({{ heading: HeadingLevel.HEADING_2, children: [new TextRun("Per-Agent Outputs")] }}),
      {agent_js}
    ]
  }}]
}});
Packer.toBuffer(doc).then(buf => fs.writeFileSync({out_esc}, buf));
"""


def _docx_generic(agent_name: str, data: dict, out: str) -> str:
    title   = f"{agent_name.title()} Agent — Output Report"
    content = json.dumps(data, indent=2)[:3000]
    out_esc = json.dumps(out)
    body_esc = json.dumps(content)
    return f"""
const {{ Document, Packer, Paragraph, TextRun, HeadingLevel }} = require('docx');
const fs = require('fs');
const doc = new Document({{
  styles: {{ default: {{ document: {{ run: {{ font: "Arial", size: 24 }} }} }} }},
  sections: [{{
    properties: {{ page: {{ size: {{ width: 12240, height: 15840 }}, margin: {{ top: 1440, right: 1440, bottom: 1440, left: 1440 }} }} }},
    children: [
      new Paragraph({{ heading: HeadingLevel.HEADING_1, children: [new TextRun({json.dumps(title)})] }}),
      new Paragraph({{ children: [new TextRun({{ text: "Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}", italics: true }})] }}),
      new Paragraph({{ children: [] }}),
      new Paragraph({{ children: [new TextRun({body_esc})] }}),
    ]
  }}]
}});
Packer.toBuffer(doc).then(buf => fs.writeFileSync({out_esc}, buf));
"""


# ─────────────────────────────────────────────────────────────────────────────
# PPTX  (pptxgenjs via Node.js — follows pptx/SKILL.md conventions)
# ─────────────────────────────────────────────────────────────────────────────

def _make_pptx(agent_name: str, data: dict, out: str):
    if agent_name == "pm":
        js = _pptx_sprint(data, out)
    elif agent_name == "marketing":
        js = _pptx_campaign(data, out)
    elif agent_name == "manager":
        js = _pptx_team_summary(data, out)
    else:
        js = _pptx_generic(agent_name, data, out)
    _run_node(js, out)


def _pptx_sprint(data: dict, out: str) -> str:
    goal    = data.get("sprint_goal", "Sprint Goal TBD")
    cap     = data.get("capacity_points", 0)
    alloc   = data.get("allocated_points", 0)
    buf     = data.get("buffer", 0)
    tickets = data.get("tickets", [])
    out_esc = json.dumps(out)

    ticket_rows = ""
    for t in tickets[:8]:
        title  = json.dumps(t.get("title", "")[:50])
        pts    = t.get("story_points", 0)
        score  = t.get("rice_score", "")
        ticket_rows += f"""
  slide2.addText([
    {{text: {title}, options: {{bold: true}}}},
    {{text: "  {pts} pts  |  RICE: {score}", options: {{color: "666666"}}}},
  ], {{x: 0.5, y: {1.2 + tickets.index(t) * 0.55:.1f}, w: 9, h: 0.45, fontSize: 13, fontFace: "Calibri"}});"""

    return f"""
const PptxGenJS = require('pptxgenjs');
const pptx = new PptxGenJS();
pptx.layout = 'LAYOUT_WIDE';

// Slide 1 — Sprint Title
const slide1 = pptx.addSlide();
slide1.background = {{ color: "1F4E79" }};
slide1.addText("Sprint Plan", {{x: 0.5, y: 1.5, w: 12, h: 1.2, fontSize: 48, bold: true, color: "FFFFFF", fontFace: "Calibri"}});
slide1.addText({json.dumps(goal)}, {{x: 0.5, y: 3.0, w: 12, h: 0.8, fontSize: 22, color: "CADCFC", fontFace: "Calibri", italic: true}});
slide1.addText("{datetime.now().strftime('%B %d, %Y')}", {{x: 0.5, y: 4.2, w: 12, h: 0.4, fontSize: 14, color: "99AACC", fontFace: "Calibri"}});

// Slide 2 — Capacity & Tickets
const slide2 = pptx.addSlide();
slide2.background = {{ color: "FFFFFF" }};
slide2.addText("Selected Tickets", {{x: 0.5, y: 0.3, w: 9, h: 0.7, fontSize: 28, bold: true, color: "1F4E79", fontFace: "Calibri"}});
slide2.addText("Capacity: {cap} pts  |  Allocated: {alloc} pts  |  Buffer: {buf} pts",
  {{x: 0.5, y: 0.9, w: 9, h: 0.4, fontSize: 14, color: "666666", fontFace: "Calibri"}});
{ticket_rows}

// Slide 3 — Stats callouts
const slide3 = pptx.addSlide();
slide3.background = {{ color: "F0F4FA" }};
slide3.addText("Sprint at a Glance", {{x: 0.5, y: 0.3, w: 12, h: 0.7, fontSize: 28, bold: true, color: "1F4E79", fontFace: "Calibri"}});
const stats = [
  ["{len(tickets)}", "Tickets"],
  ["{alloc}", "Story Points"],
  ["{buf}", "Buffer Points"],
];
stats.forEach((s, i) => {{
  const x = 0.5 + i * 4.2;
  slide3.addShape(pptx.ShapeType.rect, {{x, y: 1.5, w: 3.8, h: 2.2, fill: {{color: "1F4E79"}}, line: {{color: "1F4E79"}}}});
  slide3.addText(s[0], {{x, y: 1.6, w: 3.8, h: 1.3, fontSize: 60, bold: true, color: "FFFFFF", align: "center", fontFace: "Calibri"}});
  slide3.addText(s[1], {{x, y: 2.9, w: 3.8, h: 0.6, fontSize: 16, color: "CADCFC", align: "center", fontFace: "Calibri"}});
}});

pptx.writeFile({{fileName: {out_esc}}});
"""


def _pptx_campaign(data: dict, out: str) -> str:
    brief    = data.get("brief", "Campaign Brief")[:80]
    segment  = data.get("segment", "All Active")
    tone     = data.get("tone", "Educational")
    checklist= data.get("checklist", [])
    out_esc  = json.dumps(out)

    checklist_rows = ""
    for i, item in enumerate(checklist):
        checklist_rows += f"""
slide3.addText("{'✓' if i < 3 else '○'} {item}", {{x: 0.5, y: {1.5 + i * 0.55:.1f}, w: 11, h: 0.45, fontSize: 14, color: "{'2E7D32' if i < 3 else '333333'}", fontFace: "Calibri"}});"""

    return f"""
const PptxGenJS = require('pptxgenjs');
const pptx = new PptxGenJS();
pptx.layout = 'LAYOUT_WIDE';

// Slide 1 — Campaign Title
const slide1 = pptx.addSlide();
slide1.background = {{ color: "990011" }};
slide1.addText("Campaign Brief", {{x: 0.5, y: 1.2, w: 12, h: 1.0, fontSize: 44, bold: true, color: "FFFFFF", fontFace: "Georgia"}});
slide1.addText({json.dumps(brief)}, {{x: 0.5, y: 2.5, w: 12, h: 0.9, fontSize: 20, color: "FCF6F5", fontFace: "Calibri", italic: true}});
slide1.addText("Status: DRAFT — Pending Human Approval", {{x: 0.5, y: 3.8, w: 12, h: 0.5, fontSize: 14, color: "FFAAAA", fontFace: "Calibri"}});

// Slide 2 — Campaign details
const slide2 = pptx.addSlide();
slide2.background = {{ color: "FFFFFF" }};
slide2.addText("Campaign Details", {{x: 0.5, y: 0.3, w: 11, h: 0.7, fontSize: 28, bold: true, color: "990011", fontFace: "Georgia"}});
const details = [
  ["Audience Segment", {json.dumps(segment)}],
  ["Tone", {json.dumps(tone)}],
  ["CTA Policy", "One clear action per email"],
  ["Reading Level", "Grade 8 or below"],
  ["Send Date", "TBD — set after approval"],
];
details.forEach((d, i) => {{
  slide2.addText(d[0] + ":", {{x: 0.5, y: 1.2 + i * 0.65, w: 3.5, h: 0.55, fontSize: 15, bold: true, color: "333333", fontFace: "Calibri"}});
  slide2.addText(d[1], {{x: 4.2, y: 1.2 + i * 0.65, w: 8, h: 0.55, fontSize: 15, color: "555555", fontFace: "Calibri"}});
}});

// Slide 3 — Brand voice checklist
const slide3 = pptx.addSlide();
slide3.background = {{ color: "F9F9F9" }};
slide3.addText("Brand Voice Checklist", {{x: 0.5, y: 0.3, w: 11, h: 0.7, fontSize: 28, bold: true, color: "990011", fontFace: "Georgia"}});
{checklist_rows}

pptx.writeFile({{fileName: {out_esc}}});
"""


def _pptx_team_summary(data: dict, out: str) -> str:
    aggregated = data.get("aggregated", "")[:300]
    per_agent  = data.get("per_agent", {})
    out_esc    = json.dumps(out)
    agents     = list(per_agent.keys())

    agent_slides = ""
    COLOURS = {"accountant":"0F6E56","tax":"185FA5","pm":"534AB7",
               "marketing":"993C1D","developer":"854F0B"}
    for agent in agents:
        output = per_agent[agent]
        text   = str(output)[:250] if isinstance(output, str) else str(output.get("output",""))[:250]
        col    = COLOURS.get(agent, "333333")
        agent_slides += f"""
const s_{agent} = pptx.addSlide();
s_{agent}.background = {{ color: "FFFFFF" }};
s_{agent}.addShape(pptx.ShapeType.rect, {{x: 0, y: 0, w: 0.25, h: 5.63, fill: {{color: "{col}"}}, line: {{color: "{col}"}}}});
s_{agent}.addText("{agent.title()} Agent", {{x: 0.5, y: 0.3, w: 11, h: 0.7, fontSize: 26, bold: true, color: "{col}", fontFace: "Calibri"}});
s_{agent}.addText({json.dumps(text)}, {{x: 0.5, y: 1.2, w: 11, h: 3.5, fontSize: 13, color: "333333", fontFace: "Calibri", valign: "top"}});
"""

    return f"""
const PptxGenJS = require('pptxgenjs');
const pptx = new PptxGenJS();
pptx.layout = 'LAYOUT_WIDE';

const title = pptx.addSlide();
title.background = {{ color: "1E2761" }};
title.addText("Team Output Report", {{x: 0.5, y: 1.5, w: 12, h: 1.2, fontSize: 44, bold: true, color: "FFFFFF", fontFace: "Calibri"}});
title.addText({json.dumps(aggregated)}, {{x: 0.5, y: 3.0, w: 12, h: 1.2, fontSize: 16, color: "CADCFC", fontFace: "Calibri", italic: true}});
title.addText("{datetime.now().strftime('%B %d, %Y')}", {{x: 0.5, y: 4.5, w: 12, h: 0.4, fontSize: 13, color: "8899CC", fontFace: "Calibri"}});

{agent_slides}

pptx.writeFile({{fileName: {out_esc}}});
"""


def _pptx_generic(agent_name: str, data: dict, out: str) -> str:
    title   = f"{agent_name.title()} Agent — Output"
    content = json.dumps(data, indent=2)[:500]
    out_esc = json.dumps(out)
    return f"""
const PptxGenJS = require('pptxgenjs');
const pptx = new PptxGenJS();
pptx.layout = 'LAYOUT_WIDE';
const slide = pptx.addSlide();
slide.background = {{ color: "FFFFFF" }};
slide.addText({json.dumps(title)}, {{x: 0.5, y: 0.5, w: 12, h: 1.0, fontSize: 32, bold: true, color: "1F4E79", fontFace: "Calibri"}});
slide.addText({json.dumps(content)}, {{x: 0.5, y: 1.8, w: 12, h: 3.5, fontSize: 12, color: "333333", fontFace: "Calibri"}});
pptx.writeFile({{fileName: {out_esc}}});
"""
