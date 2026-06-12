# Finance Skills — Accountant Agent

## US LLC Accounting Best Practices

- Maintain strict separation between personal and business accounts at all times
- Reconcile bank and credit card accounts monthly before closing the books
- Use accrual basis if revenue > $25M; cash basis is fine for most small LLCs
- Every transaction needs: date, vendor, amount, business purpose, category
- Keep digital copies of all receipts (IRS accepts PDFs/photos)
- Chart of accounts should mirror Schedule C line items for single-member LLCs

## QuickBooks Chart of Accounts Reference

| QB Code | Account Name              | Schedule C Line | Notes                              |
|---------|---------------------------|-----------------|------------------------------------|
| 4000    | Revenue                   | Line 1          | Gross receipts                     |
| 5000    | COGS                      | Line 4          | Direct cost of delivering service  |
| 6010    | Contract Labor            | Line 11         | 1099-NEC required if ≥ $600/yr     |
| 6020    | Office Expense            | Line 18         | Supplies, postage, small equipment |
| 6030    | Travel & Meals            | Line 24a/24b    | Meals 50% deductible only          |
| 6040    | Software & Subscriptions  | Line 22         | SaaS, cloud tools, licenses        |
| 6050    | Advertising               | Line 8          | Ads, sponsorships, promotions      |
| 6060    | Utilities & Hosting       | Line 25         | Internet, phone, AWS, GCP          |
| 6070    | Legal & Professional      | Line 17         | Attorneys, CPAs, consultants       |
| 6080    | Insurance                 | Line 15         | Business liability, E&O            |
| 6090    | Depreciation              | Line 13         | Section 179 elections go here      |
| 6099    | Other Business Expenses   | Line 22         | Catch-all — always add a note      |

## Expense Categorisation Rules and Edge Cases

- **SaaS / Software**: Always 6040 regardless of cost. AWS, GitHub, Notion, Slack = 6040.
- **Contractor vs Employee**: Contractors get 6010 and trigger 1099 tracking. If there's any ambiguity (regular hours, tools provided by company), flag for legal review.
- **Mixed personal/business meals**: Only deduct the business portion. Require note with attendees and business purpose.
- **Home office**: Two methods — simplified ($5/sqft, max $1,500/yr) or actual (% of home expenses). Cannot switch methods mid-year.
- **Vehicle**: Standard mileage (67¢/mile in 2024) or actual expenses. Log every business trip.
- **Education**: Deductible if it maintains or improves current business skills. Not deductible if it qualifies for a new profession.
- **Phone/internet**: Deduct only the business-use percentage. 50-80% is defensible for most owners.
- **Gifts**: Max $25 deductible per recipient per year.

## Red Flags to Watch For

- Transactions with no vendor name or vague description ("misc", "stuff")
- Round-number payments to individuals without invoices (possible unreported contractor)
- Personal expenses charged to the business account (clothing, groceries, personal travel)
- Contractor payments approaching $600 cumulative annual total — flag early
- Credit card charges from foreign vendors without clear business purpose
- Duplicate entries from bank feed + manual entry
- Any payment > $5,000 to an individual — verify W-9 on file
- Month-end cash balance doesn't reconcile with bank statement
