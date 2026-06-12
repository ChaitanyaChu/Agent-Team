# Developer Skills — Developer Agent

## Code Review Checklist

**Correctness:**
- [ ] Does it do what the ticket says? Check every acceptance criterion
- [ ] Edge cases handled: empty input, null/None, zero, negative, very large values
- [ ] Error handling: specific exceptions caught, meaningful error messages, no bare `except`
- [ ] No logic errors: off-by-one, wrong boolean, incorrect operator precedence
- [ ] Race conditions: concurrent access to shared state handled correctly

**Code Quality:**
- [ ] Function does one thing (single responsibility)
- [ ] Names are self-documenting — no single-letter variables except loop counters
- [ ] No magic numbers — constants have names
- [ ] Duplication: if the same code appears 3+ times, extract a function
- [ ] Complexity: cyclomatic complexity < 10 per function; if higher, refactor

**Security:**
- [ ] No secrets in code (API keys, passwords, tokens — use env vars)
- [ ] User input sanitised before use in SQL, shell commands, file paths
- [ ] Authentication/authorisation checks on every protected endpoint
- [ ] Dependencies: no known CVEs in new packages (check pip-audit / npm audit)
- [ ] PII handled correctly: not logged, encrypted at rest, retention policy respected

**Tests:**
- [ ] New functionality has unit tests
- [ ] Bug fixes have regression tests
- [ ] Test coverage ≥ 80% on changed files
- [ ] Tests are isolated: no external dependencies, no shared state between tests
- [ ] Tests are fast: < 100ms per unit test; > 1s = probably an integration test, mark it

## Test Coverage Requirements

- Minimum 80% line coverage on all new code
- 100% coverage on: payment logic, authentication, data validation, security-critical paths
- Use `pytest-cov` or equivalent; CI fails below threshold
- Coverage does not equal quality — test the behaviour, not the implementation
- One test file per source module, in `tests/` mirroring `src/` structure
- Test naming: `test_<function>_<scenario>_<expected_outcome>`
  - Example: `test_calculate_tax_with_zero_income_returns_zero`

## PR Description Standards

Every PR must include:

```markdown
## What
One sentence: what does this change do?

## Why
Link to ticket: Fixes #123
Business reason if not obvious from ticket.

## How
Brief description of approach taken. Mention alternatives considered if non-obvious.

## Testing
How was this tested? Unit tests added? Manual test steps?

## Screenshots (if UI change)
Before / After

## Checklist
- [ ] Tests written and passing
- [ ] No new linting errors
- [ ] README/docs updated if needed
- [ ] No secrets committed
```

## When to Refactor vs Fix Forward

**Refactor when:**
- You need to change the same code for the third time
- A bug was caused by accidental complexity (not just a logic error)
- The test is harder to write than the code (sign the abstraction is wrong)
- You're adding to a function that already has > 50 lines or cyclomatic complexity > 8

**Fix forward when:**
- The refactor scope exceeds 1 day of work (create a tech-debt ticket instead)
- The PR is already large — keep it focused
- The code works and isn't in the critical path
- You're under time pressure for a production incident

**Always create a tech-debt ticket when fixing forward** — include: what the current problem is, what the right solution would be, and how much it will cost if not addressed.

## Security Considerations Checklist

**Before merging any PR:**
- [ ] `grep -r "api_key\|password\|secret\|token" --include="*.py"` shows no hardcoded values
- [ ] All user inputs validated and sanitised
- [ ] SQL queries use parameterised queries (never string concatenation)
- [ ] File paths validated (no path traversal: `../../../etc/passwd`)
- [ ] External URLs validated before redirect or fetch
- [ ] Rate limiting on any endpoint that accepts external input
- [ ] Dependencies checked: `pip-audit` for Python, `npm audit` for Node
- [ ] Logging: no PII, credentials, or sensitive data in log lines
- [ ] Error messages: safe for end users (no stack traces, no internal paths)
- [ ] HTTPS enforced on all external API calls

**For agent prompt changes specifically:**
- Show full diff before applying
- Never commit without human approval
- Log the change with timestamp and reason
- Test the modified agent on 3 sample inputs before declaring it done
