# Aria Agent Team

A multi-agent AI system where Claude orchestrates 5 specialized agents — Accountant, Tax, PM, Marketing, and Developer — to run business operations end-to-end. No n8n, no Zapier. Pure Claude API with A2A HTTP calls, a custom MCP server, per-agent critic validation, and a human approval gate before any live action executes.

## Architecture

```
run_team.py
    └── ManagerAgent (port 8000)              ← Claude Sonnet as orchestrator
            ├── AccountantAgent (port 8001)       Gmail · Sheets · QuickBooks
            ├── TaxAgent        (port 8002)       IRS Schedule C · 1099 tracking
            ├── PMAgent         (port 8003)       Jira · Notion · RICE scoring
            ├── MarketingAgent  (port 8004)       HubSpot · Mailchimp · brand voice
            └── DeveloperAgent  (port 8005)       GitHub · PR review · test writing

                                              ↕ A2A HTTP between agents
                            ⚠️  All live actions queued for human approval

custom-mcp/server.py (port 9000)              submit_for_approval · get_tax_categories
critics/critic.py                             Claude Haiku validates every agent output
```

## How it works

1. **Manager** receives a natural language task and calls Claude to decompose it into sub-tasks with agent assignments and parallel/sequential flags
2. Independent sub-tasks run **in parallel** via `ThreadPoolExecutor`
3. Dependent sub-tasks run **sequentially** — each gets the previous agent's output as context
4. Every agent output passes through a **Critic** (Claude Haiku) that validates domain-specific rules before returning
5. Any action touching a live system (QuickBooks, GitHub, Jira, email) hits the **human approval gate** first — nothing executes automatically

### Agent-to-agent escalation

- **Accountant → Tax:** auto-escalates contractor payments ≥ $500 YTD for 1099 review
- **PM → Developer:** auto-briefs the Developer agent when a ticket is marked Ready for Dev
- **Developer → PM:** escalates blockers back as ticket status updates

### Critic validation (Claude Haiku)

Every agent output is validated before it's returned. Validation is agent-specific:

| Agent | Critic checks |
|---|---|
| Accountant | Amount plausibility, Schedule C match, QB code correctness, 1099 flags |
| Tax | IRS rule citations, calculation accuracy, 1099 logic, JSON completeness |
| PM | AC format (Given/When/Then), RICE fields numeric, user value stated |
| Marketing | Brand voice, single CTA, no banned phrases, Grade 8 reading level |
| Developer | Tests present, minimal change principle, AC met, no secrets in code |
| Manager | All sub-tasks completed, no conflicts, full approval detail |

### Skill injection

Each agent's system prompt is extended at startup with domain knowledge from `skills/*.md`:

| Agent | Knowledge |
|---|---|
| Accountant | QB chart of accounts, Schedule C rules, SaaS vendor classification |
| Tax | IRS 1099-NEC rules, quarterly estimate calculations, safe harbour rules |
| PM | RICE scoring, OST framework, sprint planning, escalation triggers |
| Marketing | Campaign structure, A/B testing methodology, performance benchmarks |
| Developer | Code review checklist, test coverage standards, PR description format |

## What each agent does

**Accountant** — scans Gmail for receipts, extracts vendor/amount/date, applies Schedule C categorisation, flags contractor payments and 1099 triggers, writes to Google Sheets, pushes approved rows to QuickBooks

**Tax** — reviews flagged transactions, calculates quarterly estimated taxes (Form 1040-ES), tracks 1099-NEC thresholds per contractor, generates year-end CPA packages

**PM** — prioritises backlogs with RICE scoring, writes PRDs with Given/When/Then acceptance criteria, creates Jira tickets, plans sprints, briefs the Developer agent

**Marketing** — drafts email campaigns with brand voice enforcement (banned phrases, Grade 8 reading level, single CTA), segments audiences via CRM, proposes A/B tests with 95% significance targets

**Developer** — reads GitHub repos, implements tickets with minimal-change principle, writes pytest tests (≥80% coverage), opens PRs, reviews code against a security/style checklist, updates agent prompts with diff + approval

## Installation

```bash
git clone https://github.com/ChaitanyaChu/Aria-Agent-Team.git
cd Aria-Agent-Team

python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

pip install -r requirements.txt
npm install  # for DOCX/PPTX output generation

cp .env.example .env
# Required: ANTHROPIC_API_KEY, COMPANY_NAME
```

## Running

```bash
# Full team — Manager decomposes and routes
python run_team.py "Prepare Q2 financial summary"
python run_team.py "Launch new product — plan the first 90 days"

# Single agent — bypass the Manager
python run_team.py --agent accountant "Scan Gmail receipts for May"
python run_team.py --agent tax "Calculate Q3 estimated tax"
python run_team.py --agent pm "Prioritise the backlog"
python run_team.py --agent developer "Review PR #42"

# Full stack with servers
./start.sh "Prepare Q2 financial summary"

# Scheduled mode — polls Google Sheets task inbox every 5 minutes
python run_team.py
```

## Example task decomposition

```
Task: "Scan all May receipts, check for 1099 issues, give me a P&L summary"

Manager plan:
  1. [accountant] ‖ parallel    Scan Gmail receipts for May, categorise transactions
  2. [tax]        → sequential  Review contractor payments flagged by Accountant
  3. [accountant] → sequential  Generate May P&L summary from categorised data
```

## Human approval gate

Every live system action is queued before execution:

```
════════════════════════════════════════════════════════════════
  ⚠️  APPROVAL REQUIRED  [APPROVAL-0001]
  Agent:   accountant
  Action:  log_to_quickbooks
  Vendor:  J. Smith Consulting   Amount: $2,500.00   Category: Contract labor
  Flags:   ['contractor_payment', '1099_threshold_approaching_ytd_2500.00']
════════════════════════════════════════════════════════════════
```

The MCP server at `localhost:9000` also exposes `list_pending_approvals`, `approve`, and `reject` endpoints.

## MCP integrations

Google Workspace (Gmail, Drive, Calendar, Sheets) is pre-configured. Optional integrations:

| Service | Env var | Agent |
|---|---|---|
| QuickBooks | `QB_MCP_URL` | Accountant, Tax |
| GitHub | `GITHUB_TOKEN` | Developer |
| Atlassian/Jira | `ATLASSIAN_MCP_URL` | PM |
| Notion | `NOTION_MCP_URL` | PM, Marketing |
| HubSpot | `HUBSPOT_MCP_URL` | Marketing |
| Mailchimp | `MAILCHIMP_MCP_URL` | Marketing |

## Project structure

```
├── agents/
│   ├── base_agent.py       API loop, tool-use, critic integration, A2A calls
│   ├── manager.py          Orchestrator — plan, parallel/sequential, aggregate
│   ├── accountant.py
│   ├── tax.py
│   ├── pm.py
│   ├── marketing.py
│   └── developer.py
├── critics/
│   └── critic.py           Haiku-powered per-agent validation
├── custom-mcp/
│   └── server.py           Approval gate + tax category lookup (port 9000)
├── prompts/
│   └── system_prompts.py
├── skills/                 Domain knowledge injected into prompts at startup
│   ├── finance.md
│   ├── tax.md
│   ├── pm.md
│   ├── marketing.md
│   └── developer.md
├── registry.json           Agent ports, models, capabilities
├── run_team.py
├── start.sh
└── requirements.txt
```
